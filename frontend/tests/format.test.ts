import { describe, expect, it } from "vitest";
import { date, dateTime, daysBetween, hours, humanize, money, moneyShort, num, pct, plural } from "@/lib/format";

describe("format", () => {
  it("formats percentages and empties", () => {
    expect(pct(0.8125)).toBe("81%");
    expect(pct(0.8125, 1)).toBe("81.3%");
    expect(pct(null)).toBe("–");
  });
  it("formats numbers with grouping", () => {
    expect(num(7859)).toBe("7,859");
    expect(num(2.4412, 2)).toBe("2.44");
    expect(num(undefined)).toBe("–");
  });
  it("treats naive timestamps as UTC", () => {
    expect(dateTime("2026-12-15T06:00:00")).toBe("Dec 15, 06:00");
    expect(dateTime("2026-12-15T06:00:00+00:00")).toBe("Dec 15, 06:00");
    expect(date("2013-04-10")).toBe("Apr 10, 2013");
  });
  it("switches hours to days past two days", () => {
    expect(hours(20)).toBe("20 h");
    expect(hours(163)).toBe("6.8 d");
  });
  it("pluralizes", () => {
    expect(plural(1, "transfer")).toBe("1 transfer");
    expect(plural(45, "transfer")).toBe("45 transfers");
  });
  it("formats money exactly and compactly", () => {
    expect(money(65550)).toBe("$65,550");
    expect(money(3462, 2)).toBe("$3,462.00");
    expect(moneyShort(1_240_000)).toBe("$1.2M");
    expect(moneyShort(45_300)).toBe("$45.3k");
    expect(moneyShort(271_405)).toBe("$271k");
    expect(money(null)).toBe("–");
  });
  it("humanizes codes and counts days", () => {
    expect(humanize("FALSE_POSITIVE")).toBe("False positive");
    expect(daysBetween("2026-12-19", "2027-01-14")).toBe(26);
  });
});
