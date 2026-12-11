import { describe, expect, it } from "vitest";
import { citedSources, domainOf } from "./sources";

const src = (n: number) => ({ title: `S${n}`, url: `https://site${n}.example.com/a?id=${n}`, score: 0.5 });
const six = [1, 2, 3, 4, 5, 6].map(src);

const article = `# Title

Intro with a claim [1] and another [2].

## Section

More text [3].

## Sources

1. [S2 title](https://site2.example.com/a?id=2)
2. [S5 title](https://site5.example.com/a?id=5)
3. [S6 title](https://site6.example.com/a?id=6/)
`;

describe("citedSources", () => {
  it("maps three cited of six sources to their [n]", () => {
    const cited = citedSources(article, six);
    expect([...cited.entries()]).toEqual([
      [six[1].url, 1],
      [six[4].url, 2],
      [six[5].url, 3],
    ]);
  });

  it("ignores links outside the Sources list", () => {
    const md = `Body [link](${six[0].url}).\n\n## Sources\n\n1. [S2](${six[1].url})\n\n## After\n\n2. [S3](${six[2].url})\n`;
    expect([...citedSources(md, six).entries()]).toEqual([[six[1].url, 1]]);
  });

  it("reads a bare URL and a heading in any case", () => {
    const md = `### sources\n\n4. S4 - ${six[3].url}\n`;
    expect([...citedSources(md, six).entries()]).toEqual([[six[3].url, 4]]);
  });

  it("reads a link whose URL has balanced parentheses", () => {
    const wiki = { title: "W", url: "https://en.example.org/wiki/Codec_(video)", score: 0.5 };
    const md = `## Sources\n\n1. [W](https://en.example.org/wiki/Codec_(video))\n`;
    expect([...citedSources(md, [wiki]).entries()]).toEqual([[wiki.url, 1]]);
  });

  it("matches across scheme, host case, www., fragment and trailing slashes", () => {
    const list = [
      { title: "A", url: "https://www.a.example.com/p/", score: 0.5 },
      { title: "B", url: "http://b.example.com/q?x=1", score: 0.5 },
      { title: "C", url: "https://c.example.com/Path", score: 0.5 },
    ];
    const md = [
      "## Sources",
      "1. [A](http://A.Example.com/p#section)",
      "2. [B](https://www.b.example.com/q?x=1/)",
      "3. [C](https://c.example.com/path)",
    ].join("\n");
    // The path stays case-sensitive: C is not matched.
    expect([...citedSources(md, list).entries()]).toEqual([
      [list[0].url, 1],
      [list[1].url, 2],
    ]);
  });

  it("is empty without a Sources list", () => {
    expect(citedSources("Just text [1].", six).size).toBe(0);
    expect(citedSources("", six).size).toBe(0);
  });
});

describe("domainOf", () => {
  it("drops www. and keeps the host", () => {
    expect(domainOf("https://www.example.com/x")).toBe("example.com");
    expect(domainOf("https://news.example.org/x")).toBe("news.example.org");
  });

  it("returns the input when it is not a URL", () => {
    expect(domainOf("not a url")).toBe("not a url");
  });
});
