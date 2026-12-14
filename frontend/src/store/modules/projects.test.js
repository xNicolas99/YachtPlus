import { expect, it, vi } from "vitest";
import axios from "axios";
import router from "@/router/index";
import projects from "./projects";

vi.mock("axios", () => ({ default: { post: vi.fn() } }));
vi.mock("@/utils/operations", () => ({ runTrackedOperation: vi.fn() }));
vi.mock("@/router/index", () => ({ default: { currentRoute: { value: {} } } }));

it.each(["ProjectAction", "ProjectAppAction"])("refreshes the open project's full details after %s", async action => {
  router.currentRoute.value = { name: "Project Details", params: { projectName: "demo" } };
  axios.post.mockResolvedValue({ data: [{ name: "demo", services: {} }] });
  const ctx = { commit: vi.fn(), dispatch: vi.fn() };
  await projects.actions[action](ctx, { Project: "demo", Name: action === "ProjectAction" ? "demo" : "web", Action: "start" });
  expect(ctx.dispatch).toHaveBeenCalledWith("readProject", "demo");
  expect(ctx.commit).not.toHaveBeenCalledWith("setProjects", expect.anything());
});
