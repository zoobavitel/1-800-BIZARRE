import {
  b2aAllocationForStandard,
  b2aRewardWithSwap,
  xpOwnedAllocationForAbility,
} from "./abilityRefund";

const pick = (id, kind, extra = {}) => ({
  id,
  allocation_type: "LEVEL_UP_PLAYBOOK_ABILITY",
  undone_at: null,
  xp_cost: 10,
  metadata: { picked: { kind, id: 7, name: "Technique" } },
  ...extra,
});

describe("xpOwnedAllocationForAbility", () => {
  test("returns the active playbook pick that bought this ability", () => {
    const rows = [pick(41, "spin")];
    const ability = { type: "spin", id: 7, name: "Technique" };
    expect(xpOwnedAllocationForAbility(ability, rows)?.id).toBe(41);
  });

  test("returns null for a free pick with no allocation", () => {
    const rows = [
      { id: 3, allocation_type: "MINOR_ADVANCE", undone_at: null, metadata: {} },
    ];
    expect(
      xpOwnedAllocationForAbility({ type: "spin", id: 7, name: "T" }, rows),
    ).toBeNull();
  });

  test("ignores undone allocations", () => {
    const rows = [pick(41, "spin", { undone_at: "2026-11-01T00:00:00Z" })];
    expect(
      xpOwnedAllocationForAbility({ type: "spin", id: 7, name: "T" }, rows),
    ).toBeNull();
  });

  test("matches kind as well as id", () => {
    const rows = [pick(41, "hamon")];
    expect(
      xpOwnedAllocationForAbility({ type: "spin", id: 7, name: "T" }, rows),
    ).toBeNull();
  });

  test("returns null for non-playbook abilities", () => {
    const rows = [pick(41, "spin")];
    expect(
      xpOwnedAllocationForAbility({ type: "custom", id: 7, name: "T" }, rows),
    ).toBeNull();
  });
});

const b2a = (id, metadata, extra = {}) => ({
  id,
  allocation_type: "LEVEL_UP_STAT",
  undone_at: null,
  xp_cost: 10,
  metadata: { stand_stat: "power", b_to_a_reward: true, ...metadata },
  ...extra,
});

describe("b2aAllocationForStandard", () => {
  const twoStd = b2a(50, {
    reward_branch: "two_standard",
    added_standard_ability_ids: [3, 4],
  });

  test("finds the B→A advance that granted this standard", () => {
    expect(
      b2aAllocationForStandard({ type: "standard", id: 4 }, [twoStd])?.id,
    ).toBe(50);
  });

  test("returns null for a standard no B→A advance granted", () => {
    expect(
      b2aAllocationForStandard({ type: "standard", id: 9 }, [twoStd]),
    ).toBeNull();
  });

  test("ignores undone advances and non-standard abilities", () => {
    const undone = { ...twoStd, undone_at: "2026-11-01T00:00:00Z" };
    expect(
      b2aAllocationForStandard({ type: "standard", id: 4 }, [undone]),
    ).toBeNull();
    expect(b2aAllocationForStandard({ type: "spin", id: 4 }, [twoStd])).toBeNull();
  });
});

describe("b2aRewardWithSwap", () => {
  test("two_standard: swaps one id and keeps the other", () => {
    const alloc = b2a(50, {
      reward_branch: "two_standard",
      added_standard_ability_ids: [3, 4],
    });
    expect(b2aRewardWithSwap(alloc, [], 4, 8)).toEqual({
      branch: "two_standard",
      standard_ability_ids: [3, 8],
    });
  });

  test("two_unique: keeps unique abilities from the character's grants", () => {
    const alloc = b2a(51, {
      reward_branch: "two_unique_plus_one_standard",
      added_standard_ability_ids: [5],
    });
    const grants = [
      { allocation_id: 51, slot: 1, name: "Second", uses: ["does b"] },
      { allocation_id: 51, slot: 0, name: "First", uses: ["does a"] },
      { allocation_id: 99, slot: 0, name: "Other", uses: ["x"] },
    ];
    expect(b2aRewardWithSwap(alloc, grants, 5, 8)).toEqual({
      branch: "two_unique_plus_one_standard",
      unique_abilities: [
        { name: "First", use: "does a" },
        { name: "Second", use: "does b" },
      ],
      standard_ability_id: 8,
    });
  });

  test("prefers a stored reward when the advance has one", () => {
    const alloc = b2a(52, {
      reward: {
        branch: "two_unique_plus_one_standard",
        unique_abilities: [
          { name: "A", use: "a" },
          { name: "B", use: "b" },
        ],
        standard_ability_id: 5,
      },
      added_standard_ability_ids: [5],
    });
    expect(b2aRewardWithSwap(alloc, [], 5, 8).unique_abilities).toEqual([
      { name: "A", use: "a" },
      { name: "B", use: "b" },
    ]);
  });
});
