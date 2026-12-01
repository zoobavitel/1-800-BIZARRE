/**
 * Playbook (Hamon/Spin) picks bought with XP are recorded as
 * LEVEL_UP_PLAYBOOK_ABILITY allocations with metadata.picked {kind, id}.
 * Returns the active allocation that bought this ability, or null for free picks.
 * @param {{ type?: string, id?: number | string }} ability
 * @param {Array<object>} allocations
 */
export function xpOwnedAllocationForAbility(ability, allocations) {
  const kind = String(ability?.type || "").toLowerCase();
  if (kind !== "spin" && kind !== "hamon") return null;
  const abilityId = Number(ability?.id);
  if (!Number.isFinite(abilityId)) return null;
  return (
    (allocations || []).find((a) => {
      if (a.undone_at) return false;
      if (a.allocation_type !== "LEVEL_UP_PLAYBOOK_ABILITY") return false;
      const picked = a.metadata?.picked;
      return (
        String(picked?.kind || "").toLowerCase() === kind &&
        Number(picked?.id) === abilityId
      );
    }) || null
  );
}

/** Standard ids an active B→A Stand Coin advance granted. */
function b2aStandardIds(alloc) {
  const meta = alloc?.metadata || {};
  const reward = meta.reward || {};
  const ids = meta.added_standard_ability_ids?.length
    ? meta.added_standard_ability_ids
    : reward.standard_ability_ids ||
      (reward.standard_ability_id != null ? [reward.standard_ability_id] : []);
  return ids.map(Number);
}

/**
 * Returns the active B→A advance (LEVEL_UP_STAT with b_to_a_reward) that
 * granted this standard ability, or null.
 * @param {{ type?: string, id?: number | string }} ability
 * @param {Array<object>} allocations
 */
export function b2aAllocationForStandard(ability, allocations) {
  if (String(ability?.type || "").toLowerCase() !== "standard") return null;
  const abilityId = Number(ability?.id);
  if (!Number.isFinite(abilityId)) return null;
  return (
    (allocations || []).find(
      (a) =>
        !a.undone_at &&
        a.allocation_type === "LEVEL_UP_STAT" &&
        a.metadata?.b_to_a_reward &&
        !a.metadata?.reward_pending &&
        b2aStandardIds(a).includes(abilityId),
    ) || null
  );
}

/**
 * Builds the B→A reward to re-add with `oldId` replaced by `newId`.
 * Live advances may not store `reward`; their unique abilities are read from
 * the character's advancement_ability_grants for that allocation.
 * @param {object} alloc
 * @param {Array<object>} grants character.advancement_ability_grants
 * @param {number} oldId
 * @param {number} newId
 */
export function b2aRewardWithSwap(alloc, grants, oldId, newId) {
  const meta = alloc?.metadata || {};
  const reward = meta.reward || {};
  let branch = String(reward.branch || meta.reward_branch || "").toLowerCase();
  if (branch === "custom2plus1standard") branch = "two_unique_plus_one_standard";
  const swap = (id) => (Number(id) === Number(oldId) ? Number(newId) : Number(id));
  if (branch === "two_standard") {
    return {
      branch,
      standard_ability_ids: b2aStandardIds(alloc).map(swap),
    };
  }
  let uniques = reward.unique_abilities || meta.unique_abilities;
  if (!uniques?.length) {
    uniques = (grants || [])
      .filter((g) => Number(g.allocation_id) === Number(alloc.id))
      .sort((a, b) => Number(a.slot) - Number(b.slot))
      .map((g) => ({ name: g.name, use: (g.uses || [])[0] || "" }));
  }
  return {
    branch: "two_unique_plus_one_standard",
    unique_abilities: uniques,
    standard_ability_id: swap(b2aStandardIds(alloc)[0]),
  };
}
