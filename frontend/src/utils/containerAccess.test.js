import { describe, expect, it } from "vitest";
import { canOperate, isInfrastructure } from "./containerAccess";

describe("container controls", () => {
  it("uses the action's delegated permission", () => {
    const operator = { perm_start: true };
    expect(canOperate(operator, "start")).toBe(true);
    expect(canOperate(operator, "stop")).toBe(false);
    expect(canOperate(operator, "update")).toBe(false);
    expect(canOperate({ ...operator, perm_restart: true }, "update")).toBe(true);
  });

  it("does not grant controls before the account is loaded", () => {
    expect(canOperate(null, "start")).toBe(false);
    expect(canOperate({ is_superuser: true }, "remove")).toBe(true);
  });

  it("distinguishes infrastructure labels from workload names", () => {
    expect(isInfrastructure({ name: "yachtplus-demo" })).toBe(false);
    expect(isInfrastructure({ Config: { Labels: { "local.yachtplus.infrastructure": "fail2ban" } } })).toBe(true);
    expect(isInfrastructure({ Labels: { "local.yachtplus.update-worker": "true" } })).toBe(true);
  });
});
