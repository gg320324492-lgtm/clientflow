import { beforeEach, describe, expect, it, vi } from "vitest";

const mocks = vi.hoisted(() => ({
  redirect: vi.fn((url: string) => {
    throw new Error(`REDIRECT:${url}`);
  }),
}));

vi.mock("next/navigation", () => ({
  redirect: mocks.redirect,
}));

import FollowUpPolicyPage from "../follow-up/page";
import QualificationSettingsPage from "../qualification/page";
import TeamPage from "../team/page";
import WorkspaceSettingsPage from "../workspace/page";

describe("设置页旧子页深链兼容", () => {
  beforeEach(() => {
    mocks.redirect.mockClear();
  });

  it.each([
    ["团队与角色", TeamPage, "/settings?tab=team"],
    ["跟进策略", FollowUpPolicyPage, "/settings?tab=follow-up"],
    ["资格规则", QualificationSettingsPage, "/settings?tab=qualification"],
    ["工作区设置", WorkspaceSettingsPage, "/settings?tab=workspace"],
  ])("%s 子页重定向到对应设置标签", (_name, Page, expectedUrl) => {
    expect(() => Page()).toThrow(`REDIRECT:${expectedUrl}`);
    expect(mocks.redirect).toHaveBeenCalledWith(expectedUrl);
  });
});
