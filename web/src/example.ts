import type { CaseFile } from "./cases";

const KIA = "https://static.nhtsa.gov/odi/tsbs";

/*
 * Two cases worked through in advance, so a first visit has something finished to look at. Every
 * complaint was read on 24 December 2026, with AI help. The counts are still worked out live.
 */

/** Still open: no US recall. */
export const HEADLIGHTS: CaseFile = {
  text: "headlights go out at night",
  groups: [
    ["headlight", "headlights", "headlamp", "headlamps"],
    ["out", "off"],
    ["night", "dark"],
  ],
  make: "KIA",
  family: "SORENTO",
  first: 2016,
  last: 2018,
  marks: Object.fromEntries([
    ...[
      11510174, 11518041, 11524464, 11528652, 11531953, 11532603, 11533431, 11535171, 11537349, 11538461, 11540830,
      11541051, 11543513, 11543554, 11549560, 11552538, 11553006, 11555258, 11556228, 11563974, 11595231, 11596299,
      11605867, 11606481, 11607808, 11611556, 11614858, 11615824, 11617970, 11618414, 11621992, 11665670, 11681150,
      11694930, 11702711, 11754259, 11775235,
    ].map((odino) => [odino, "same"] as const),
    [11603995, "other"],
    [11672522, "other"],
  ]),
  notes: {
    same: "Two reports use the words but describe something else: bulbs that burned out, and an engine fault.",
    repeat: "No two reports share their wording, and none names another by its number.",
    known:
      "The US notices describe flickering. Owners describe losing their lights completely. One owner says it still happens after the repair (complaint 11775235, November 2026).",
  },
  checked: { repeat: true },
  kept: [
    {
      from: "Maker's notice WTY031",
      day: "2023-05-04",
      what: "Kia extends the warranty on the light switch to 15 years or 150,000 miles, because worn contacts “could result in intermittent headlamp flickering”.",
      url: `${KIA}/2023/MC-10235412-0001.pdf`,
      quote: "",
    },
    {
      from: "Transport Canada recall 2023449",
      day: "2023-08",
      what: "Recall in Canada. With the switch in AUTO, the fault “could cause the headlights to turn off suddenly”.",
      url: "https://recalls-rappels.canada.ca/en/alert-recall/transport-canada-recall-2023449-kia",
      quote: "",
    },
    {
      from: "Maker's notice SC330",
      day: "2025-01-30",
      what: "Kia offers US owners a free repair of the switch, for “intermittent headlamp flickering”.",
      url: `${KIA}/2025/MC-11013360-0001.pdf`,
      quote: "",
    },
  ],
  finding: "Owners of 2016 to 2018 Kia Sorentos report their headlights going out while driving at night.",
  decision: {
    choice: "raise",
    why: "Owners keep describing the same thing: driving in the dark with the switch on AUTO, and the headlights go out. Canada has recalled this car for it. We found no US recall.",
    on: "24 December 2026",
  },
  example: true,
};

/** Ended in a recall, with a gap. The words are the watchlist's, fixed before they were first run. */
export const BELTS: CaseFile = {
  text: "seat belts come undone",
  groups: [
    ["seatbelt", "belt", "buckle"],
    ["unlatched", "latch", "release", "released"],
  ],
  make: "HYUNDAI",
  family: "PALISADE",
  first: 2021,
  last: 2023,
  marks: Object.fromEntries([
    ...[
      11524514, 11538067, 11542641, 11554691, 11556737, 11558785, 11560342, 11566113, 11566483, 11568269, 11575318,
      11575360, 11575522, 11586730, 11590873, 11607964, 11608439, 11619344, 11621033, 11627833, 11629141, 11629301,
      11629586, 11630351, 11630495, 11633637, 11634511, 11634513, 11634742, 11634880, 11635133, 11635422, 11635555,
      11635829, 11635913, 11636112, 11636740, 11636962, 11637605, 11637861, 11638245, 11638377, 11638391, 11638483,
      11639164, 11639366, 11639432, 11639801, 11639848, 11639893, 11640223, 11640828, 11641782, 11642227, 11642743,
      11643196, 11644167, 11644255, 11644690, 11645508, 11645793, 11646620, 11647917, 11648563, 11648943, 11648984,
      11652441, 11652799, 11652892, 11653590, 11654002, 11654121, 11655478, 11656644, 11657378, 11657390, 11657684,
      11665095, 11665274, 11666238, 11667205, 11667698, 11669502, 11675674, 11683834, 11684629, 11685887, 11687512,
      11688129, 11694248, 11699923, 11700131, 11705381, 11711200, 11719029, 11721222, 11723484, 11723949, 11724581,
      11725682, 11726594, 11726666, 11727677, 11729669, 11731235, 11732387, 11733157, 11735193, 11741410, 11745111,
      11752076, 11754145, 11754745, 11756145, 11769293, 11770935, 11772506,
    ].map((odino) => [odino, "same"] as const),
    ...[
      11534421, 11608902, 11668595, 11679389, 11698968, 11728127, 11731473, 11733431, 11743959, 11752182, 11780329,
      11780342,
    ].map((odino) => [odino, "other"] as const),
  ]),
  notes: {
    same: "Twelve reports are about something else: a child seat, a belt that locked or would not let go, or only the wait for a repair.",
    repeat: "A few reports share wording. They are NHTSA's own summaries of phone calls, which follow a set form.",
    known:
      "The recall names the driver, passenger and second-row window seats. Seven owners report the same failure in the third row: complaints 11524514, 11542641, 11639848, 11644690, 11645793, 11685887 and 11772506.",
  },
  checked: { repeat: true },
  kept: [
    {
      from: "NHTSA investigation PE24021",
      day: "2024-08-07",
      what: "Opened into “inadvertent unlatching of seat belts” in 2020 to 2023 Palisades.",
      url: "",
      quote: "",
    },
    {
      from: "Maker's notice Z06",
      day: "2025-05-27",
      what: "Hyundai extends the warranty on the seat belt buckle to 15 years or 150,000 miles.",
      url: "https://static.nhtsa.gov/odi/tsbs/2025/MC-11018573-0001.pdf",
      quote: "",
    },
    {
      from: "Recall 25V607000",
      day: "2025-09-12",
      what: "Seat belt buckles in the “driver, passenger, and second-row window seats may fail to latch”. 568,580 vehicles.",
      url: "https://www.nhtsa.gov/recalls?nhtsaId=25V607000",
      quote: "",
    },
  ],
  finding: "Owners of 2021 to 2023 Hyundai Palisades report seat belts that won't latch, or that come undone while driving.",
  decision: {
    choice: "raise",
    why: "The recall covers the front seats and the second-row window seats. Owners report the same failure in the third row, as late as October 2026. That row deserves a look.",
    on: "24 December 2026",
  },
  example: true,
};

/** Each opens on the report it quotes. */
export const EXAMPLES = [
  {
    file: BELTS,
    about: "Recalled, but owners report it in a row the recall leaves out.",
    opens: "11634742",
    quote: "My grandson was sitting in his booster seat when the seatbelt unlatched! It was a frightening ordeal!",
  },
  {
    file: HEADLIGHTS,
    about: "Recalled in Canada. We found no US recall.",
    opens: "11621992",
    quote: "When the head lights go off I can not see and no one can see me. There is no warning when this happens.",
  },
];
