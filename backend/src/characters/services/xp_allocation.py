"""Reversible XP allocation (level-up, minor advance) for player characters."""

from __future__ import annotations

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from ..models import Ability, Character, CharacterXPAllocation, Stand

XP_TRACKS = ("insight", "prowess", "resolve", "heritage", "playbook")
TRACK_CAPS = {
    "insight": 5,
    "prowess": 5,
    "resolve": 5,
    "heritage": 5,
    "playbook": 10,
}
LEVEL_UP_COST = 10
MINOR_ADVANCE_COST = 5
SECOND_PLAYBOOK_COST = 30

STAND_STAT_FIELDS = (
    "power",
    "speed",
    "range",
    "durability",
    "precision",
    "development",
)

GRADES = ("F", "D", "C", "B", "A", "S")

FRONTEND_ACTION_TO_BACKEND = {
    "HUNT": "hunt",
    "STUDY": "study",
    "SURVEY": "survey",
    "TINKER": "tinker",
    "FINESSE": "finesse",
    "PROWL": "prowl",
    "SKIRMISH": "skirmish",
    "WRECK": "wreck",
    # Sheet + PATCH use BitD key ``attune``; clients label it BIZARRE.
    "BIZARRE": "attune",
    "ATTUNE": "attune",
    "COMMAND": "command",
    "CONSORT": "consort",
    "SWAY": "sway",
}

# Legacy XP spends wrote ``bizarre``; sheet reads ``attune``. Treat as one pool.
_ACTION_DOT_ALIASES = {
    "attune": ("attune", "bizarre"),
    "bizarre": ("attune", "bizarre"),
}


class XPAllocationError(Exception):
    """User-facing allocation failure."""

    def __init__(self, message, code="invalid"):
        super().__init__(message)
        self.message = message
        self.code = code


def validation_error_message(exc):
    """Flatten Django ValidationError into one user-facing string."""
    message_dict = getattr(exc, "message_dict", None)
    if message_dict:
        parts = []
        for key, msgs in message_dict.items():
            text = "; ".join(
                str(m) for m in (msgs if isinstance(msgs, (list, tuple)) else [msgs])
            )
            parts.append(text if key == "__all__" else f"{key}: {text}")
        if parts:
            return " ".join(parts)
    messages = getattr(exc, "messages", None)
    if messages:
        return " ".join(str(m) for m in messages)
    return str(exc) or "Character save failed."


def _normalize_track(track):
    t = str(track or "").strip().lower()
    if t not in XP_TRACKS:
        raise XPAllocationError(f"Invalid XP track: {track}")
    return t


def _normalize_stand_stat(stat):
    s = str(stat or "").strip().lower()
    if s not in STAND_STAT_FIELDS:
        raise XPAllocationError(f"Invalid Stand stat: {stat}")
    return s


def _normalize_action(action):
    raw = str(action or "").strip()
    if not raw:
        raise XPAllocationError("Action name is required.")
    upper = raw.upper()
    if upper in FRONTEND_ACTION_TO_BACKEND:
        return FRONTEND_ACTION_TO_BACKEND[upper]
    lower = raw.lower()
    # Accept legacy DB / plan payloads that still say ``bizarre``.
    if lower in ("bizarre", "attune"):
        return "attune"
    if lower in FRONTEND_ACTION_TO_BACKEND.values():
        return lower
    raise XPAllocationError(f"Unknown action: {action}")


def _grade_index(grade):
    g = str(grade or "F").upper()[:1]
    try:
        return GRADES.index(g)
    except ValueError:
        return 0


def _sheet_action_dot_total(character):
    """Sum the 12 sheet action ratings. attune and legacy bizarre count once."""
    dots = dict(getattr(character, "action_dots", None) or {})
    total = 0
    for key in (
        "hunt",
        "study",
        "survey",
        "tinker",
        "finesse",
        "prowl",
        "skirmish",
        "wreck",
        "command",
        "consort",
        "sway",
    ):
        try:
            total += max(0, int(dots.get(key) or 0))
        except (TypeError, ValueError):
            continue
    attune = bizarre = 0
    try:
        attune = max(0, int(dots.get("attune") or 0))
    except (TypeError, ValueError):
        attune = 0
    try:
        bizarre = max(0, int(dots.get("bizarre") or 0))
    except (TypeError, ValueError):
        bizarre = 0
    return total + max(attune, bizarre)


def compute_pc_level(character):
    """Sheet LEVEL: 95 XP is level 1 (6 coin pts + 7 dots). +10 XP per level.

    Reads Stand grades and action dots. Does not read or write Character.level.
    Missing grades count as D, matching gradeToIndex.
    """
    grades = _get_stand_grades(character)
    stand_points = sum(_grade_index(grades.get(field)) for field in STAND_STAT_FIELDS)
    spent = stand_points * 10 + _sheet_action_dot_total(character) * 5
    return max(1, 1 + (spent - 95) // 10)


def _bump_grade(grade):
    idx = _grade_index(grade)
    if idx >= len(GRADES) - 1:
        raise XPAllocationError(f"Cannot raise grade beyond {GRADES[-1]}.")
    return GRADES[idx + 1]


def _lower_grade(grade):
    idx = _grade_index(grade)
    if idx <= 0:
        return GRADES[0]
    return GRADES[idx - 1]


def _get_stand_grades(character):
    grades = {}
    try:
        if hasattr(character, "stand") and character.stand:
            stand = character.stand
            for field in STAND_STAT_FIELDS:
                grades[field] = str(getattr(stand, field, "D")).upper()[:1]
    except Exception:
        pass
    if not grades and character.coin_stats:
        for field in STAND_STAT_FIELDS:
            val = character.coin_stats.get(field)
            if val is not None:
                grades[field] = str(val).upper()[:1]
    for field in STAND_STAT_FIELDS:
        grades.setdefault(field, "D")
    return grades


def _set_stand_grade(character, field, grade):
    grade = str(grade).upper()[:1]
    if grade not in GRADES:
        raise XPAllocationError(f"Invalid grade: {grade}")
    try:
        if hasattr(character, "stand") and character.stand:
            setattr(character.stand, field, grade)
            character.stand.save(update_fields=[field])
            # Keep derived mirror in sync
            coin_stats = dict(character.coin_stats or {})
            for f in STAND_STAT_FIELDS:
                coin_stats[f] = str(getattr(character.stand, f)).upper()[:1]
            character.coin_stats = coin_stats
            return
    except Exception:
        pass
    coin_stats = dict(character.coin_stats or {})
    coin_stats[field] = grade
    character.coin_stats = coin_stats


def _snapshot(character):
    action_dots = dict(character.action_dots or {})
    return {
        "xp_clocks": dict(character.xp_clocks or {}),
        "coin_stats": _get_stand_grades(character),
        "action_dots": action_dots,
        "standard_ability_ids": list(
            character.standard_abilities.values_list("id", flat=True)
        ),
        "advancement_ability_grants": list(
            character.advancement_ability_grants or []
        ),
        "total_xp_spent": int(character.total_xp_spent or 0),
        "stand_coin_points_gained": int(character.stand_coin_points_gained or 0),
        "action_dice_gained": int(character.action_dice_gained or 0),
        "heritage_points_gained": int(character.heritage_points_gained or 0),
        "bonus_hp_from_xp": int(character.bonus_hp_from_xp or 0),
        "unallocated_xp": int(character.unallocated_xp or 0),
        "secondary_playbook": character.secondary_playbook,
    }


def _restore_snapshot(character, snap, *, restore_xp_clocks=True):
    if restore_xp_clocks:
        character.xp_clocks = dict(snap.get("xp_clocks") or {})
    for field, grade in (snap.get("coin_stats") or {}).items():
        if field in STAND_STAT_FIELDS:
            _set_stand_grade(character, field, grade)
    character.action_dots = dict(snap.get("action_dots") or {})
    character.total_xp_spent = int(snap.get("total_xp_spent") or 0)
    character.stand_coin_points_gained = int(snap.get("stand_coin_points_gained") or 0)
    character.action_dice_gained = int(snap.get("action_dice_gained") or 0)
    character.heritage_points_gained = int(snap.get("heritage_points_gained") or 0)
    character.bonus_hp_from_xp = int(snap.get("bonus_hp_from_xp") or 0)
    if "unallocated_xp" in snap:
        character.unallocated_xp = int(snap.get("unallocated_xp") or 0)
    if "secondary_playbook" in snap:
        character.secondary_playbook = snap.get("secondary_playbook") or None
    character.advancement_ability_grants = list(
        snap.get("advancement_ability_grants") or []
    )
    std_ids = snap.get("standard_ability_ids") or []
    character.standard_abilities.set(std_ids)


def _spend_xp(character, track, cost):
    track = _normalize_track(track)
    clocks = dict(character.xp_clocks or {})
    current = int(clocks.get(track, 0) or 0)
    if current < cost:
        raise XPAllocationError(
            f"Not enough XP on {track} track (have {current}, need {cost})."
        )
    clocks[track] = current - cost
    character.xp_clocks = clocks


def _spend_xp_source(character, *, xp_track=None, from_pool=False, cost):
    """Spend ``cost`` from free pool or from a named track. Returns source label."""
    if from_pool:
        pool = int(character.unallocated_xp or 0)
        if pool < cost:
            raise XPAllocationError(
                f"Not enough XP in free pool (have {pool}, need {cost})."
            )
        character.unallocated_xp = pool - cost
        return "pool"
    track = _normalize_track(xp_track)
    _spend_xp(character, track, cost)
    return track


def _refund_xp(character, track, cost):
    track = _normalize_track(track)
    clocks = dict(character.xp_clocks or {})
    current = int(clocks.get(track, 0) or 0)
    new_val = current + cost
    # Innate stand-dice XP can push playbook past 10; refunds must restore overflow.
    if track != "playbook":
        cap = TRACK_CAPS[track]
        if new_val > cap:
            raise XPAllocationError(
                f"Cannot refund {cost} XP to {track}: would exceed cap ({cap})."
            )
    clocks[track] = new_val
    character.xp_clocks = clocks


def _refund_xp_for_undo(character, track, cost):
    """Refund a spend on undo without clobbering GM grants on other tracks.

    Adds ``cost`` back to the spent track only. Attribute/heritage tracks clamp
    at TRACK_CAPS; playbook is uncapped so innate overflow survives Take advance
    undo. Does not restore the full ``payload_before`` clocks snapshot.
    """
    track = _normalize_track(track)
    clocks = dict(character.xp_clocks or {})
    current = int(clocks.get(track, 0) or 0)
    added = current + int(cost or 0)
    if track == "playbook":
        clocks[track] = added
    else:
        cap = TRACK_CAPS[track]
        clocks[track] = min(cap, added)
    character.xp_clocks = clocks


def _action_dot_keys(action_key):
    return _ACTION_DOT_ALIASES.get(action_key, (action_key,))


def _read_action_dot(dots, action_key):
    return max(int(dots.get(k, 0) or 0) for k in _action_dot_keys(action_key))


def _bump_action_dot(character, action_key, delta=1):
    dots = dict(character.action_dots or {})
    # Canonical key matches sheet hydrate / PATCH (BitD ``attune`` for BIZARRE).
    canonical = "attune" if action_key in ("attune", "bizarre") else action_key
    cur = _read_action_dot(dots, canonical)
    new_val = cur + delta
    if new_val < 0:
        raise XPAllocationError(f"Cannot reduce {canonical} below 0.")
    if new_val > 4:
        raise XPAllocationError(f"Action {canonical} cannot exceed 4 dots.")
    dots[canonical] = new_val
    if canonical == "attune":
        dots.pop("bizarre", None)
    character.action_dots = dots


def _apply_b_to_a_reward(character, allocation_id, reward):
    branch = str(reward.get("branch") or "").strip().lower()
    # Legacy clients still send the old branch name for this reward.
    if branch == "custom2plus1standard":
        branch = "two_unique_plus_one_standard"
    added_standard = []

    if branch == "two_unique_plus_one_standard":
        legacy_keys = ("custom_name", "custom_uses")
        if any(reward.get(k) is not None for k in legacy_keys):
            raise XPAllocationError(
                "B→A reward now grants two unique abilities with one function each. "
                "Send 'unique_abilities': [{name, use}, {name, use}] instead of "
                "custom_name/custom_uses."
            )
        entries = reward.get("unique_abilities")
        if not isinstance(entries, list) or len(entries) != 2:
            raise XPAllocationError(
                "B→A reward requires exactly 2 unique abilities."
            )
        parsed = []
        for entry in entries:
            if not isinstance(entry, dict):
                raise XPAllocationError(
                    "Each unique ability must have a name and a function."
                )
            name = str(entry.get("name") or "").strip()
            use = str(entry.get("use") or "").strip()
            if not name:
                raise XPAllocationError("Each unique ability needs a name.")
            if not use:
                raise XPAllocationError(
                    f"Unique ability '{name}' needs its one function filled in."
                )
            parsed.append((name, use))
        std_id = reward.get("standard_ability_id")
        if not std_id:
            raise XPAllocationError("Standard ability is required for B→A reward.")
        try:
            ability = Ability.objects.get(pk=int(std_id))
        except (Ability.DoesNotExist, TypeError, ValueError):
            raise XPAllocationError("Invalid standard ability for B→A reward.")
        character.standard_abilities.add(ability)
        added_standard.append(ability.id)
        grants = list(character.advancement_ability_grants or [])
        for slot, (name, use) in enumerate(parsed):
            grants.append(
                {
                    "allocation_id": allocation_id,
                    "custom_ability_type": "single_with_1_use",
                    "slot": slot,
                    "name": name,
                    "uses": [use],
                }
            )
        character.advancement_ability_grants = grants
    elif branch == "two_standard":
        ids = reward.get("standard_ability_ids") or []
        if not isinstance(ids, list) or len(ids) != 2:
            raise XPAllocationError("Two standard abilities are required for B→A reward.")
        for raw_id in ids:
            try:
                ability = Ability.objects.get(pk=int(raw_id))
            except (Ability.DoesNotExist, TypeError, ValueError):
                raise XPAllocationError("Invalid standard ability for B→A reward.")
            character.standard_abilities.add(ability)
            added_standard.append(ability.id)
    else:
        raise XPAllocationError(
            "B→A reward requires branch 'two_standard' or "
            "'two_unique_plus_one_standard' (alias custom2plus1standard)."
        )

    return added_standard


def _consume_pending_or_spend(
    character, *, xp_track=None, from_pool=False, cost, require_pending=False
):
    """
    Prefer redeeming an open PendingAdvance on xp_track (no mark spend).

    Pool −cost level-ups are removed (Plan A). Legacy full-track spend still
    works when require_pending is False and marks cover cost (pre-migration).
    Returns (source_label, pending_or_none).
    """
    from characters.models import PendingAdvance
    from characters.services.advancement import oldest_open_pending

    if from_pool:
        raise XPAllocationError(
            "Level-up / advance from free pool is removed. "
            "Allocate pool XP onto a track, then Take advance when a pending fills."
        )
    track = _normalize_track(xp_track)
    pending = oldest_open_pending(character, track)
    if pending is not None:
        return track, pending
    if require_pending:
        raise XPAllocationError(
            f"No open pending advance on {track}. "
            "Fill the track (or allocate from Available XP) first."
        )
    # Legacy: marks still sitting at/above cost (pre–credit_xp migration).
    _spend_xp(character, track, cost)
    return track, None


def _mark_pending_redeemed(pending, allocation):
    if pending is None:
        return
    from django.utils import timezone
    from characters.models import PendingAdvance

    pending.status = PendingAdvance.STATUS_REDEEMED_MANUAL
    pending.applied_at = timezone.now()
    pending.applied_allocation = allocation
    pending.save(
        update_fields=["status", "applied_at", "applied_allocation"]
    )


def xp_owned_playbook_pick_ids(character):
    """Hamon/Spin ids bought with active LEVEL_UP_PLAYBOOK_ABILITY allocations."""
    owned = {"hamon": set(), "spin": set()}
    rows = CharacterXPAllocation.objects.filter(
        character=character,
        allocation_type="LEVEL_UP_PLAYBOOK_ABILITY",
        undone_at__isnull=True,
    )
    for alloc in rows:
        picked = (alloc.metadata or {}).get("picked") or {}
        kind = picked.get("kind")
        if kind in owned and picked.get("id") is not None:
            owned[kind].add(int(picked["id"]))
    return owned


def non_foundation_playbook_ability_count(hamon_abilities, spin_abilities):
    """Non-foundation Hamon + Spin picks (shared quota)."""
    count = 0
    for ha in hamon_abilities or []:
        if getattr(ha, "hamon_type", None) != "FOUNDATION":
            count += 1
    for sa in spin_abilities or []:
        if getattr(sa, "spin_type", None) != "FOUNDATION":
            count += 1
    return count


def playbook_ability_slot_budget(character):
    """SRD: one free L1 pick + one slot per playbook ability advance."""
    if character is None or not getattr(character, "pk", None):
        return 1
    advances = CharacterXPAllocation.objects.filter(
        character=character,
        allocation_type="LEVEL_UP_PLAYBOOK_ABILITY",
        undone_at__isnull=True,
    ).count()
    return 1 + advances


def character_has_acquired_stand(character):
    """True for Stand primaries or Spin/Hamon who redeemed acquire_stand."""
    if character is None:
        return False
    pb = str(getattr(character, "playbook", None) or "STAND").upper()
    if pb == "STAND":
        return True
    if not getattr(character, "pk", None):
        return False
    return CharacterXPAllocation.objects.filter(
        character=character,
        allocation_type="LEVEL_UP_ACQUIRE_STAND",
        undone_at__isnull=True,
    ).exists()


def allocation_summary(allocation):
    """Human-readable summary for API/UI."""
    meta = allocation.metadata or {}
    if meta.get("from_pending"):
        track_label = allocation.get_xp_track_display()
        base = f"Redeem pending on {track_label}"
    elif meta.get("from_pool"):
        base = f"−{allocation.xp_cost} XP from free pool"
    else:
        track_label = allocation.get_xp_track_display()
        base = f"−{allocation.xp_cost} XP from {track_label}"
    if allocation.allocation_type == "LEVEL_UP_STAT":
        stat = meta.get("stand_stat", "")
        old_g = meta.get("old_grade", "")
        new_g = meta.get("new_grade", "")
        detail = f"+1 {stat.upper()} ({old_g}→{new_g})"
        if meta.get("b_to_a_reward"):
            detail += f" · B→A reward ({meta.get('reward_branch', '')})"
        return f"{base} · {detail}"
    if allocation.allocation_type == "LEVEL_UP_DOTS":
        actions = meta.get("actions") or []
        return f"{base} · +2 dots ({', '.join(actions)})"
    if allocation.allocation_type == "LEVEL_UP_HERITAGE":
        return f"{base} · +1 heritage ability"
    if allocation.allocation_type == "LEVEL_UP_PLAYBOOK_ABILITY":
        return f"{base} · +1 playbook ability pick"
    if allocation.allocation_type == "LEVEL_UP_ACQUIRE_STAND":
        return f"{base} · acquire Stand (Coin D across)"
    if allocation.allocation_type == "BUY_HP":
        return f"{base} · +1 HP"
    if allocation.allocation_type == "MINOR_ADVANCE":
        action = meta.get("action", "")
        return f"{base} · +1 {action.upper()} dot"
    if allocation.allocation_type == "UNLOCK_SECOND_PLAYBOOK":
        pb = meta.get("secondary_playbook", "")
        return f"{base} · unlock second playbook ({pb})"
    return base


@transaction.atomic
def apply_level_up(
    character,
    *,
    xp_track,
    choice,
    stand_stat=None,
    actions=None,
    reward=None,
    defer_b_to_a_reward=False,
    from_pool=False,
):
    choice = str(choice or "").strip().lower()
    if choice not in (
        "stat",
        "dots",
        "heritage",
        "playbook_ability",
        "acquire_stand",
    ):
        raise XPAllocationError(
            "choice must be 'stat', 'dots', 'heritage', "
            "'playbook_ability', or 'acquire_stand'."
        )

    from characters.services.respec import ensure_chargen_baseline

    ensure_chargen_baseline(character)
    before = _snapshot(character)
    track, pending = _consume_pending_or_spend(
        character,
        xp_track=xp_track,
        from_pool=from_pool,
        cost=LEVEL_UP_COST,
        require_pending=False,
    )
    character.total_xp_spent = int(character.total_xp_spent or 0) + LEVEL_UP_COST

    primary_playbook = str(character.playbook or "STAND").upper()
    has_stand = character_has_acquired_stand(character)

    if track == "playbook" and primary_playbook in ("HAMON", "SPIN"):
        if choice == "acquire_stand":
            if has_stand:
                raise XPAllocationError("This character already has a Stand.")
        elif choice == "playbook_ability":
            pass
        elif choice == "stat":
            if not has_stand:
                raise XPAllocationError(
                    "Acquire a Stand (one playbook fill) before advancing Stand Coin."
                )
        else:
            raise XPAllocationError(
                "Spin/Hamon playbook fills: +1 playbook ability, acquire Stand, "
                "or +1 Stand Coin (after Stand acquired)."
            )
    elif track == "playbook" and primary_playbook == "STAND":
        if choice == "playbook_ability":
            raise XPAllocationError(
                "Stand users spend playbook advances on Stand Coin stats."
            )
        if choice == "acquire_stand":
            raise XPAllocationError("Stand users already have a Stand.")
        if choice not in ("stat", "dots", "heritage"):
            raise XPAllocationError(
                "Stand playbook fills advance a Stand Coin stat."
            )
    if choice == "playbook_ability" and primary_playbook not in ("HAMON", "SPIN"):
        raise XPAllocationError(
            "Playbook ability advances are for Hamon/Spin primary characters."
        )
    if choice == "acquire_stand" and primary_playbook not in ("HAMON", "SPIN"):
        raise XPAllocationError(
            "Acquire Stand is for Hamon/Spin characters without a Stand."
        )

    metadata = {
        "xp_track": track,
        "choice": choice,
        "from_pool": False,
        "from_pending": pending is not None,
        "pending_id": pending.id if pending else None,
    }
    allocation_type = None

    if choice == "playbook_ability":
        allocation_type = "LEVEL_UP_PLAYBOOK_ABILITY"
        allocation = CharacterXPAllocation.objects.create(
            character=character,
            allocation_type=allocation_type,
            xp_track=track,
            xp_cost=LEVEL_UP_COST,
            payload_before=before,
            payload_after={},
            metadata=metadata,
        )
    elif choice == "acquire_stand":
        for field in STAND_STAT_FIELDS:
            _set_stand_grade(character, field, "D")
        allocation_type = "LEVEL_UP_ACQUIRE_STAND"
        allocation = CharacterXPAllocation.objects.create(
            character=character,
            allocation_type=allocation_type,
            xp_track=track,
            xp_cost=LEVEL_UP_COST,
            payload_before=before,
            payload_after={},
            metadata=metadata,
        )
    elif choice == "stat":
        stat = _normalize_stand_stat(stand_stat)
        grades = _get_stand_grades(character)
        old_grade = grades.get(stat, "D")
        if old_grade == "S":
            raise XPAllocationError(f"{stat} is already S-rank.")
        if old_grade == "A" and not character.gm_can_have_s_rank_stand_stats:
            raise XPAllocationError(
                f"{stat} is already A-rank (max for PCs unless GM allows S)."
            )
        new_grade = _bump_grade(old_grade)
        if new_grade == "S" and not character.gm_can_have_s_rank_stand_stats:
            raise XPAllocationError("S-rank requires GM permission.")

        b_to_a = old_grade == "B" and new_grade == "A"
        if b_to_a and not reward and not defer_b_to_a_reward:
            raise XPAllocationError(
                "Raising a stat from B to A requires a reward choice."
            )

        _set_stand_grade(character, stat, new_grade)
        character.stand_coin_points_gained = (
            int(character.stand_coin_points_gained or 0) + 1
        )
        allocation_type = "LEVEL_UP_STAT"
        metadata.update(
            {
                "stand_stat": stat,
                "old_grade": old_grade,
                "new_grade": new_grade,
                "b_to_a_reward": b_to_a,
            }
        )

        allocation = CharacterXPAllocation.objects.create(
            character=character,
            allocation_type=allocation_type,
            xp_track=track,
            xp_cost=LEVEL_UP_COST,
            payload_before=before,
            payload_after={},
            metadata=metadata,
        )

        if b_to_a and reward:
            added = _apply_b_to_a_reward(character, allocation.id, reward)
            metadata["reward_branch"] = reward.get("branch")
            metadata["added_standard_ability_ids"] = added
            metadata["reward_pending"] = False
            allocation.metadata = metadata
            allocation.save(update_fields=["metadata"])
        elif b_to_a and defer_b_to_a_reward:
            metadata["reward_pending"] = True
            allocation.metadata = metadata
            allocation.save(update_fields=["metadata"])

    elif choice == "heritage":
        character.heritage_points_gained = (
            int(character.heritage_points_gained or 0) + 1
        )
        allocation_type = "LEVEL_UP_HERITAGE"
        allocation = CharacterXPAllocation.objects.create(
            character=character,
            allocation_type=allocation_type,
            xp_track=track,
            xp_cost=LEVEL_UP_COST,
            payload_before=before,
            payload_after={},
            metadata=metadata,
        )

    elif choice == "dots":
        raw_actions = actions or []
        if not isinstance(raw_actions, list) or len(raw_actions) != 2:
            raise XPAllocationError("Level-up dots path requires exactly 2 actions.")
        backend_actions = [_normalize_action(a) for a in raw_actions]
        for action_key in backend_actions:
            _bump_action_dot(character, action_key, 1)
        character.action_dice_gained = int(character.action_dice_gained or 0) + 2
        allocation_type = "LEVEL_UP_DOTS"
        metadata["actions"] = backend_actions
        allocation = CharacterXPAllocation.objects.create(
            character=character,
            allocation_type=allocation_type,
            xp_track=track,
            xp_cost=LEVEL_UP_COST,
            payload_before=before,
            payload_after={},
            metadata=metadata,
        )

    try:
        after = _snapshot(character)
        allocation.payload_after = after
        allocation.save(update_fields=["payload_after"])
        character.save()
        _mark_pending_redeemed(pending, allocation)
    except ValidationError as exc:
        raise XPAllocationError(validation_error_message(exc)) from exc
    allocation.refresh_from_db()
    return allocation


def get_pending_stand_a_reward(character):
    """Newest non-undone LEVEL_UP_STAT with B→A reward still unpaid."""
    for allocation in list_allocations(character):
        meta = allocation.metadata or {}
        if (
            allocation.allocation_type == "LEVEL_UP_STAT"
            and meta.get("b_to_a_reward")
            and meta.get("reward_pending")
        ):
            return {
                "allocation_id": allocation.id,
                "stand_stat": meta.get("stand_stat"),
                "old_grade": meta.get("old_grade"),
                "new_grade": meta.get("new_grade"),
                "gm_forced": bool(meta.get("gm_forced")),
                "xp_track": allocation.xp_track,
            }
    return None


@transaction.atomic
def complete_pending_stand_a_reward(character, *, allocation_id, reward):
    """Player (or GM) claims deferred B→A ability reward for an allocation."""
    try:
        allocation_id = int(allocation_id)
    except (TypeError, ValueError):
        raise XPAllocationError("allocation_id is required.")

    try:
        allocation = CharacterXPAllocation.objects.select_for_update().get(
            pk=allocation_id,
            character=character,
            undone_at__isnull=True,
        )
    except CharacterXPAllocation.DoesNotExist:
        raise XPAllocationError("Pending Stand A reward allocation not found.")

    meta = dict(allocation.metadata or {})
    if not meta.get("b_to_a_reward") or not meta.get("reward_pending"):
        raise XPAllocationError("This allocation has no pending B→A reward.")

    added = _apply_b_to_a_reward(character, allocation.id, reward)
    meta["reward_branch"] = reward.get("branch")
    meta["added_standard_ability_ids"] = added
    meta["reward_pending"] = False
    allocation.metadata = meta
    allocation.payload_after = _snapshot(character)
    allocation.save(update_fields=["metadata", "payload_after"])
    character.save()
    allocation.refresh_from_db()
    return allocation


@transaction.atomic
def apply_gm_forced_stand_stat(
    character,
    *,
    stand_stat,
    reward=None,
    xp_track="playbook",
):
    """
    GM force +1 Stand Coin grade as a full playbook advance.

    If the chosen track lacks LEVEL_UP_COST XP, top it up to the cost first
    (capped at the track maximum) so the spend matches a normal advance.

    B→A: when reward is omitted, defer ability picks to the player sheet
    (reward_pending on the allocation). Passing reward still applies immediately.
    """
    track = _normalize_track(xp_track)
    stat = _normalize_stand_stat(stand_stat)
    grades = _get_stand_grades(character)
    old_grade = grades.get(stat, "D")
    defer_b_to_a = old_grade == "B" and not reward

    clocks = dict(character.xp_clocks or {})
    current = int(clocks.get(track, 0) or 0)
    granted = 0
    if current < LEVEL_UP_COST:
        cap = TRACK_CAPS[track]
        target = min(cap, LEVEL_UP_COST)
        if target < LEVEL_UP_COST:
            raise XPAllocationError(
                f"Cannot GM-force stand advance: {track} track cap is {cap}."
            )
        granted = target - current
        clocks[track] = target
        character.xp_clocks = clocks
        character.save(update_fields=["xp_clocks"])

    allocation = apply_level_up(
        character,
        xp_track=track,
        choice="stat",
        stand_stat=stat,
        reward=reward,
        defer_b_to_a_reward=defer_b_to_a,
    )
    meta = dict(allocation.metadata or {})
    meta["gm_forced"] = True
    if granted:
        meta["gm_forced_xp_granted"] = granted
    allocation.metadata = meta
    allocation.save(update_fields=["metadata"])
    allocation.refresh_from_db()
    return allocation


@transaction.atomic
def apply_gm_forced_stand_stat_decrease(character, *, stand_stat, user=None):
    """
    GM force −1 Stand Coin grade on the session/campaign coin.

    Prefer undoing the tip-of-stack LEVEL_UP_STAT for this axis (clean XP
    reverse). Otherwise drop the grade directly for chargen-origin stats
    (no XP refund). Sheet PATCH cannot write stand grades post-chargen.
    """
    stat = _normalize_stand_stat(stand_stat)
    old_grade = _get_stand_grades(character).get(stat, "D")
    if _grade_index(old_grade) <= 0:
        raise XPAllocationError(f"{stat} is already F-rank.")

    latest = (
        CharacterXPAllocation.objects.filter(
            character=character, undone_at__isnull=True
        )
        .order_by("-created_at", "-id")
        .first()
    )
    if (
        latest
        and latest.allocation_type == "LEVEL_UP_STAT"
        and str((latest.metadata or {}).get("stand_stat") or "").lower() == stat
    ):
        return undo_allocation(character, latest, user=user)

    # Older LEVEL_UP_STAT for this axis exists but is blocked by newer spends.
    for alloc in CharacterXPAllocation.objects.filter(
        character=character,
        undone_at__isnull=True,
        allocation_type="LEVEL_UP_STAT",
    ).order_by("-created_at", "-id"):
        if str((alloc.metadata or {}).get("stand_stat") or "").lower() == stat:
            tip = latest.allocation_type if latest else "unknown"
            raise XPAllocationError(
                f"Cannot lower {stat}: undo newer XP spends first "
                f"(latest is {tip}), then lower again — or undo from the sheet."
            )

    # Chargen-origin grade (never raised via LEVEL_UP_STAT): direct drop.
    new_grade = _lower_grade(old_grade)
    _set_stand_grade(character, stat, new_grade)
    if old_grade == "A":
        for alloc in list_allocations(character):
            meta = dict(alloc.metadata or {})
            if (
                alloc.allocation_type == "LEVEL_UP_STAT"
                and str(meta.get("stand_stat") or "").lower() == stat
                and meta.get("reward_pending")
            ):
                meta["reward_pending"] = False
                meta["gm_cleared_pending_on_decrease"] = True
                alloc.metadata = meta
                alloc.save(update_fields=["metadata"])
                break
    try:
        character.save()
    except ValidationError as exc:
        raise XPAllocationError(validation_error_message(exc)) from exc
    return None


@transaction.atomic
def apply_minor_advance(character, *, xp_track, action, from_pool=False):
    """Redeem an attribute-track pending (or legacy 5 marks) for +1 action dot."""
    action_key = _normalize_action(action)
    track = _normalize_track(xp_track)
    if track not in ("insight", "prowess", "resolve"):
        raise XPAllocationError(
            "Minor advances only redeem insight, prowess, or resolve pendings."
        )

    from characters.services.respec import ensure_chargen_baseline

    ensure_chargen_baseline(character)
    before = _snapshot(character)
    track, pending = _consume_pending_or_spend(
        character,
        xp_track=track,
        from_pool=from_pool,
        cost=MINOR_ADVANCE_COST,
        require_pending=False,
    )
    character.total_xp_spent = int(character.total_xp_spent or 0) + MINOR_ADVANCE_COST
    _bump_action_dot(character, action_key, 1)
    character.action_dice_gained = int(character.action_dice_gained or 0) + 1

    allocation = CharacterXPAllocation.objects.create(
        character=character,
        allocation_type="MINOR_ADVANCE",
        xp_track=track,
        xp_cost=MINOR_ADVANCE_COST,
        payload_before=before,
        payload_after={},
        metadata={
            "action": action_key,
            "xp_track": track,
            "from_pool": False,
            "from_pending": pending is not None,
            "pending_id": pending.id if pending else None,
        },
    )
    after = _snapshot(character)
    allocation.payload_after = after
    allocation.save(update_fields=["payload_after"])
    character.save()
    _mark_pending_redeemed(pending, allocation)
    allocation.refresh_from_db()
    return allocation


@transaction.atomic
def apply_buy_hp(character, *, xp_track=None, from_pool=False):
    """Redeem a heritage pending (or legacy 5 marks) for +1 bonus HP."""
    if from_pool:
        raise XPAllocationError(
            "Buying HP from the free pool is removed. "
            "Fill the heritage track, then Take advance."
        )
    track = _normalize_track(xp_track or "heritage")
    if track != "heritage":
        raise XPAllocationError("Heritage HP advances redeem the heritage track only.")

    from characters.services.respec import ensure_chargen_baseline

    ensure_chargen_baseline(character)
    before = _snapshot(character)
    track, pending = _consume_pending_or_spend(
        character,
        xp_track=track,
        from_pool=False,
        cost=MINOR_ADVANCE_COST,
        require_pending=False,
    )
    character.total_xp_spent = int(character.total_xp_spent or 0) + MINOR_ADVANCE_COST
    character.bonus_hp_from_xp = int(character.bonus_hp_from_xp or 0) + 1

    allocation = CharacterXPAllocation.objects.create(
        character=character,
        allocation_type="BUY_HP",
        xp_track=track,
        xp_cost=MINOR_ADVANCE_COST,
        payload_before=before,
        payload_after={},
        metadata={
            "from_pool": False,
            "xp_track": track,
            "from_pending": pending is not None,
            "pending_id": pending.id if pending else None,
        },
    )
    after = _snapshot(character)
    allocation.payload_after = after
    allocation.save(update_fields=["payload_after"])
    character.save()
    _mark_pending_redeemed(pending, allocation)
    allocation.refresh_from_db()
    return allocation


def second_playbook_unlocked(character):
    """Legacy: True if a second playbook was ever unlocked (grandfathered)."""
    if getattr(character, "secondary_playbook", None):
        return True
    return CharacterXPAllocation.objects.filter(
        character=character,
        allocation_type="UNLOCK_SECOND_PLAYBOOK",
        undone_at__isnull=True,
    ).exists()


@transaction.atomic
def apply_unlock_second_playbook(character, *, secondary_playbook, from_pool=True):
    """Removed: no 30 XP second-playbook purchase (Plan A single-playbook)."""
    del character, secondary_playbook, from_pool
    raise XPAllocationError(
        "Second playbook unlock is removed. Cross-playbook abilities cost one "
        "playbook fill each; acquiring a Stand is one playbook fill."
    )


@transaction.atomic
def undo_allocation(character, allocation, *, user=None):
    if allocation.undone_at:
        raise XPAllocationError("This allocation was already undone.")
    if allocation.character_id != character.id:
        raise XPAllocationError("Allocation does not belong to this character.")

    latest = (
        CharacterXPAllocation.objects.filter(
            character=character, undone_at__isnull=True
        )
        .order_by("-created_at", "-id")
        .first()
    )
    if latest and latest.id != allocation.id:
        raise XPAllocationError(
            "Undo the most recent allocation first (newest spend first)."
        )

    _restore_snapshot(character, allocation.payload_before, restore_xp_clocks=False)
    meta = allocation.metadata or {}
    if allocation.allocation_type == "UNLOCK_SECOND_PLAYBOOK" and (
        "playbook_spent" in meta or "pool_spent" in meta
    ):
        # Combined-wallet unlock: restore clocks from snapshot for playbook + pool
        before = allocation.payload_before or {}
        character.xp_clocks = dict(before.get("xp_clocks") or character.xp_clocks or {})
        if "unallocated_xp" in before:
            character.unallocated_xp = int(before.get("unallocated_xp") or 0)
        if "secondary_playbook" in before:
            character.secondary_playbook = before.get("secondary_playbook") or None
    elif meta.get("from_pending"):
        # Marks were already cleared when pending minted; reopen the pending.
        from characters.models import PendingAdvance

        pending_id = meta.get("pending_id")
        if pending_id:
            PendingAdvance.objects.filter(
                pk=pending_id, character=character
            ).update(
                status=PendingAdvance.STATUS_OPEN,
                applied_at=None,
                applied_allocation=None,
            )
    elif meta.get("from_pool"):
        # Snapshot already restored unallocated_xp; do not also refund a track.
        pass
    else:
        _refund_xp_for_undo(character, allocation.xp_track, allocation.xp_cost)
    character.save()
    allocation.undone_at = timezone.now()
    allocation.undone_by = user
    allocation.save(update_fields=["undone_at", "undone_by"])
    return allocation


@transaction.atomic
def redo_allocation(character, allocation, *, user=None):
    if not allocation.undone_at:
        raise XPAllocationError("This allocation is active (not undone).")
    if allocation.character_id != character.id:
        raise XPAllocationError("Allocation does not belong to this character.")

    latest_undone = (
        CharacterXPAllocation.objects.filter(
            character=character, undone_at__isnull=False
        )
        .order_by("-undone_at", "-id")
        .first()
    )
    if not latest_undone or latest_undone.id != allocation.id:
        raise XPAllocationError(
            "Redo the most recently undone allocation first."
        )

    after = allocation.payload_after or {}
    if not after:
        raise XPAllocationError("Cannot redo: missing post-spend snapshot.")

    _restore_snapshot(character, after)
    character.save()
    allocation.undone_at = None
    allocation.undone_by = None
    allocation.save(update_fields=["undone_at", "undone_by"])
    return allocation


def list_allocations(character, *, include_undone=False):
    qs = CharacterXPAllocation.objects.filter(character=character)
    if not include_undone:
        qs = qs.filter(undone_at__isnull=True)
    return qs.order_by("-created_at", "-id")
