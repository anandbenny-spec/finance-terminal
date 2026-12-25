// WCAG 2.2 contrast of the colour tokens, computed from globals.css (Design 01 §8.1, as revised 29 Oct 2026), so a
// later colour change can't slip under the floor unnoticed. Both palettes are held to the same floors.
import { describe, expect, it } from "vitest";
import { lightVariables, readWeb, resolveVar, rootVariables } from "./css";

type RGBA = [number, number, number, number];
const darkVars = rootVariables(readWeb("app/globals.css"));
const lightOverrides = lightVariables(readWeb("app/globals.css"));
const lightVars = new Map([...darkVars, ...lightOverrides]);

function parse(value: string): RGBA {
  const hex = /^#([0-9a-f]{6})$/i.exec(value);
  if (hex) {
    const n = parseInt(hex[1], 16);
    return [(n >> 16) & 255, (n >> 8) & 255, n & 255, 1];
  }
  const fn = /^rgb\(\s*(\d+)\s+(\d+)\s+(\d+)\s*(?:\/\s*([\d.]+))?\s*\)$/i.exec(value);
  if (fn) return [Number(fn[1]), Number(fn[2]), Number(fn[3]), fn[4] === undefined ? 1 : Number(fn[4])];
  throw new Error(`cannot parse colour: ${value}`);
}
const colourOf = (vars: Map<string, string>, name: string): RGBA => parse(resolveVar(vars, name));

/** `top` painted over an opaque `under`. */
function over(top: RGBA, under: RGBA): RGBA {
  const a = top[3];
  return [0, 1, 2].map((i) => top[i] * a + under[i] * (1 - a)).concat(1) as RGBA;
}
function luminance([r, g, b]: RGBA): number {
  const lin = (c: number) => {
    const s = c / 255;
    return s <= 0.03928 ? s / 12.92 : ((s + 0.055) / 1.055) ** 2.4;
  };
  return 0.2126 * lin(r) + 0.7152 * lin(g) + 0.0722 * lin(b);
}
function ratio(a: RGBA, b: RGBA): number {
  const [hi, lo] = [luminance(a), luminance(b)].sort((x, y) => y - x);
  return (hi + 0.05) / (lo + 0.05);
}

/** OKLab (Björn Ottosson): sRGB to linear, to LMS, cube root, to Lab. */
function oklab([r, g, b]: RGBA): [number, number, number] {
  const lin = (c: number) => {
    const s = c / 255;
    return s <= 0.04045 ? s / 12.92 : ((s + 0.055) / 1.055) ** 2.4;
  };
  const [R, G, B] = [lin(r), lin(g), lin(b)];
  const l = Math.cbrt(0.4122214708 * R + 0.5363325363 * G + 0.0514459929 * B);
  const m = Math.cbrt(0.2119034982 * R + 0.6806995451 * G + 0.1073969566 * B);
  const sx = Math.cbrt(0.0883024619 * R + 0.2817188376 * G + 0.6299787005 * B);
  return [
    0.2104542553 * l + 0.793617785 * m - 0.0040720468 * sx,
    1.9779984951 * l - 2.428592205 * m + 0.4505937099 * sx,
    0.0259040371 * l + 0.7827717662 * m - 0.808675766 * sx,
  ];
}
function deltaE100(a: RGBA, b: RGBA): number {
  const [x, y] = [oklab(a), oklab(b)];
  return 100 * Math.hypot(x[0] - y[0], x[1] - y[1], x[2] - y[2]);
}

/** Machado, Oliveira and Fernandes 2009, severity 1.0, applied in linear RGB. */
const MACHADO: Record<"protanopia" | "deuteranopia" | "tritanopia", number[][]> = {
  protanopia: [
    [0.152286, 1.052583, -0.204868],
    [0.114503, 0.786281, 0.099216],
    [-0.003882, -0.048116, 1.051998],
  ],
  deuteranopia: [
    [0.367322, 0.860646, -0.227968],
    [0.280085, 0.672501, 0.047413],
    [-0.01182, 0.04294, 0.968881],
  ],
  tritanopia: [
    [1.255528, -0.076749, -0.178779],
    [-0.078411, 0.930809, 0.147602],
    [0.004733, 0.691367, 0.3039],
  ],
};

function linearise(c: number): number {
  const s = c / 255;
  return s <= 0.04045 ? s / 12.92 : ((s + 0.055) / 1.055) ** 2.4;
}
function encode(c: number): number {
  const x = Math.min(1, Math.max(0, c));
  return (x <= 0.0031308 ? 12.92 * x : 1.055 * x ** (1 / 2.4) - 0.055) * 255;
}

function simulate(kind: keyof typeof MACHADO, colour: RGBA): RGBA {
  const [r, g, b] = [linearise(colour[0]), linearise(colour[1]), linearise(colour[2])];
  const m = MACHADO[kind];
  return [
    encode(m[0][0] * r + m[0][1] * g + m[0][2] * b),
    encode(m[1][0] * r + m[1][1] * g + m[1][2] * b),
    encode(m[2][0] * r + m[2][1] * g + m[2][2] * b),
    1,
  ];
}

const SERIES = ["--series-1", "--series-2", "--series-3"] as const;
const CVD = ["protanopia", "deuteranopia", "tritanopia"] as const;

function worstNormal(vars: Map<string, string>): number {
  let worst = Infinity;
  for (let i = 0; i < SERIES.length; i++) {
    for (let j = i + 1; j < SERIES.length; j++) {
      worst = Math.min(worst, deltaE100(colourOf(vars, SERIES[i]), colourOf(vars, SERIES[j])));
    }
  }
  return worst;
}

function worstCvd(vars: Map<string, string>): number {
  let worst = Infinity;
  for (const kind of CVD) {
    for (let i = 0; i < SERIES.length; i++) {
      for (let j = i + 1; j < SERIES.length; j++) {
        worst = Math.min(worst, deltaE100(simulate(kind, colourOf(vars, SERIES[i])), simulate(kind, colourOf(vars, SERIES[j]))));
      }
    }
  }
  return worst;
}

const SURFACES = ["--canvas", "--panel", "--raised", "--active"];

function contrastSuite(name: string, vars: Map<string, string>, recordedLowest?: { ink3: number; lineInput: number }) {
  const colour = (token: string): RGBA => colourOf(vars, token);

  describe(`text and mark contrast (Design 01 §8.1, ${name})`, () => {
    for (const text of ["--ink-1", "--ink-2", "--ink-3", "--highlight", "--up", "--down", "--warn"]) {
      for (const surface of SURFACES) {
        it(`${text} on ${surface} is at least 4.5:1`, () => {
          expect(ratio(colour(text), colour(surface))).toBeGreaterThanOrEqual(4.5);
        });
      }
    }

    for (const base of ["--panel", "--raised"]) {
      it(`--ins-ink and --del-ink on their washes over ${base} are at least 4.5:1`, () => {
        const b = colour(base);
        expect(ratio(colour("--ins-ink"), over(colour("--ins-wash"), b))).toBeGreaterThanOrEqual(4.5);
        expect(ratio(colour("--del-ink"), over(colour("--del-wash"), b))).toBeGreaterThanOrEqual(4.5);
      });
    }

    it("--ink-1 on --highlight-wash over --panel is at least 4.5:1", () => {
      expect(ratio(colour("--ink-1"), over(colour("--highlight-wash"), colour("--panel")))).toBeGreaterThanOrEqual(4.5);
    });

    it("--ink-1 on --highlight-wash over --raised is at least 4.5:1", () => {
      expect(ratio(colour("--ink-1"), over(colour("--highlight-wash"), colour("--raised")))).toBeGreaterThanOrEqual(4.5);
    });

    it("the citation chip's [n] (--highlight) on --raised is at least 4.5:1", () => {
      expect(ratio(colour("--highlight"), colour("--raised"))).toBeGreaterThanOrEqual(4.5);
    });

    it("keeps the accent apart from body text: OKLab ΔE × 100 between --highlight and --ink-1 is at least 6.5", () => {
      expect(deltaE100(colour("--highlight"), colour("--ink-1"))).toBeGreaterThanOrEqual(6.5);
    });

    it("--highlight-ink on --highlight is at least 4.5:1", () => {
      expect(ratio(colour("--highlight-ink"), colour("--highlight"))).toBeGreaterThanOrEqual(4.5);
    });

    for (const surface of ["--panel", "--raised"]) {
      it(`--line-input on ${surface} is at least 3:1`, () => {
        expect(ratio(colour("--line-input"), colour(surface))).toBeGreaterThanOrEqual(3);
      });
    }

    for (const s of ["--series-1", "--series-2", "--series-3"]) {
      it(`${s} on --panel is at least 3:1`, () => {
        expect(ratio(colour(s), colour("--panel"))).toBeGreaterThanOrEqual(3);
      });
    }

    if (recordedLowest) {
      it("matches Design 01 §8.1's recorded lowest pairs", () => {
        expect(ratio(colour("--ink-3"), colour("--active"))).toBeCloseTo(recordedLowest.ink3, 1);
        expect(ratio(colour("--line-input"), colour("--raised"))).toBeCloseTo(recordedLowest.lineInput, 1);
      });
    }
  });
}

contrastSuite("dark", darkVars, { ink3: 4.92, lineInput: 3.32 });
contrastSuite("light", lightVars);

function seriesSuite(name: string, vars: Map<string, string>) {
  describe(`series pair separation (${name})`, () => {
    it("keeps the worst colour-blind pair at least 8 (Machado 2009, severity 1.0, OKLab ΔE × 100)", () => {
      expect(worstCvd(vars)).toBeGreaterThanOrEqual(8);
    });
    it("keeps the worst normal-vision pair at least 15 (OKLab ΔE × 100)", () => {
      expect(worstNormal(vars)).toBeGreaterThanOrEqual(15);
    });
    it("keeps cyan (--series-1) against --up at least 15", () => {
      expect(deltaE100(colourOf(vars, "--series-1"), colourOf(vars, "--up"))).toBeGreaterThanOrEqual(15);
    });
    it("keeps magenta (--series-3) against --down at least 9.5", () => {
      // Dark's recorded 9.5 is this distance to one decimal (9.47).
      expect(Number(deltaE100(colourOf(vars, "--series-3"), colourOf(vars, "--down")).toFixed(1))).toBeGreaterThanOrEqual(9.5);
    });
  });
}

seriesSuite("dark", darkVars);
seriesSuite("light", lightVars);

describe("series pair maths against dark's recorded results", () => {
  it("reproduces 8.1, 16.2, 15.8 and 9.5", () => {
    expect(worstCvd(darkVars)).toBeCloseTo(8.1, 1);
    expect(worstNormal(darkVars)).toBeCloseTo(16.2, 1);
    expect(deltaE100(colourOf(darkVars, "--series-1"), colourOf(darkVars, "--up"))).toBeCloseTo(15.8, 1);
    expect(deltaE100(colourOf(darkVars, "--series-3"), colourOf(darkVars, "--down"))).toBeCloseTo(9.5, 1);
  });
});
