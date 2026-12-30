/**
 * Site navigation links, shared by the hamburger drawer and (later) the
 * wide-screen top bar (issues #326-#329).
 *
 * Link shapes:
 * - { label, page }            → onPageChange(page)
 * - { label, page, payload }   → onPageChange(page, payload)
 * - { label, href }            → window.location.href = href
 * - { label, soon: true }      → not clickable yet, shown as "soon"
 */

const rulesLink = (label, slug) =>
  slug
    ? { label, page: "rules", payload: { section: slug } }
    : { label, page: "rules" };

export const RULES_MECHANICS = [
  rulesLink("Heritages", "heritage"),
  rulesLink(
    "Playbooks (Stand / Spin / Hamon)",
    "stand-playbook-example-builds",
  ),
  rulesLink("Vice", "vice"),
  rulesLink("Trauma & Stress", "stress-trauma"),
  rulesLink("Action Ratings", "action-roll"),
  rulesLink("Devil's Bargain", "consequences-harm"),
];

export const RULES_RESOURCES = [
  rulesLink("How to Play", "the-basics"),
  rulesLink("Basic Rules", "the-core-system"),
  rulesLink("Glossary", "resources"),
  rulesLink("Character Sheet", "character-creation"),
  rulesLink("Full SRD", null),
];

/**
 * Drawer sections in display order. Each section holds one or more groups;
 * a group with a heading renders a subheader above its links.
 */
export const NAV_SECTIONS = [
  {
    key: "play",
    num: "01",
    title: "Play Game",
    groups: [
      {
        links: [
          { label: "Characters", page: "character" },
          { label: "Character Options", page: "character-options" },
          { label: "Campaigns", page: "campaigns" },
          { label: "Connect to GM", page: "campaigns" },
          { label: "GM — NPCs", page: "npcs" },
          { label: "Ability Browser", page: "abilities" },
          { label: "View Homebrew", page: "homebrew" },
          { label: "Virtual Table", soon: true },
        ],
      },
    ],
  },
  {
    key: "rules",
    num: "02",
    title: "Rules",
    groups: [
      { heading: "Mechanics", links: RULES_MECHANICS },
      { heading: "Resources", links: RULES_RESOURCES },
    ],
  },
  {
    key: "library",
    num: "03",
    title: "Library",
    groups: [
      {
        links: [
          rulesLink("Basic Rules", "the-core-system"),
          rulesLink("Full SRD", null),
        ],
      },
    ],
  },
];

export const NAV_FOOTER_LINKS = [
  { label: "Patch Notes", page: "patch-notes" },
  { label: "Licenses", page: "licenses" },
  {
    label: "Report Error",
    href: "mailto:?subject=1(800)BIZARRE%20error%20report",
  },
];
