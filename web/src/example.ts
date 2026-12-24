import type { CaseFile } from "./cases";

const KIA = "https://static.nhtsa.gov/odi/tsbs";

/**
 * A case we worked through ourselves, so a first visit has something finished to look at.
 * All 39 complaints were read on 24 December 2026. The counts are still worked out live.
 */
export const EXAMPLE: CaseFile = {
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
