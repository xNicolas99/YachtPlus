import axios from "axios";
import { runTrackedOperation } from "@/utils/operations";
import router from "@/router/index";

const state = {
  projects: [],
  isLoading: false,
  action: ""
};

const mutations = {
  setProjects(state, projects) {
    state.projects = projects;
  },
  setProject(state, project) {
    const idx = state.projects.findIndex(x => x.name === project.name);
    if (idx < 0) {
      state.projects.push(project);
    } else {
      state.projects.splice(idx, 1, project);
    }
  },
  addProject(state, project) {
    state.projects.push(project);
  },
  removeProject(state, project) {
    const idx = state.projects.findIndex(x => x.name === project.name);
    if (idx < 0) {
      return;
    }
    state.projects.splice(idx, 1);
  },
  setLoading(state, loading) {
    state.isLoading = loading;
  },
  setAction(state, action) {
    state.action = action;
  }
};

// Do not replace the active detail view with the abbreviated list payload.
function viewingDetails(name) {
  const route = router.currentRoute?.value;
  return route?.name === "Project Details" && route.params.projectName === name;
}

const actions = {
  _readProjects({ commit }) {
    const url = "/compose/";
    commit("setLoading", true);
    return new Promise((resolve, reject) => {
      axios
        .get(url)
        .then(response => {
          const projects = response.data;
          commit("setProjects", projects);
          resolve(projects);
        })
        .catch(error => {
          commit("snackbar/setErr", error, { root: true });
          reject(error);
        })
        .finally(() => {
          commit("setLoading", false);
        });
    });
  },
  readProjects({ commit }) {
    commit("setLoading", true);
    const url = "/compose/";
    axios
      .get(url)
      .then(response => {
        const projects = response.data;
        commit("setProjects", projects);
      })
      .catch(err => {
        commit("snackbar/setErr", err, { root: true });
      })
      .finally(() => {
        commit("setLoading", false);
      });
  },
  readProject({ commit }, Name) {
    const url = `/compose/${Name}`;
    commit("setLoading", true);
    return new Promise((resolve, reject) => {
      axios
        .get(url)
        .then(response => {
          const project = response.data;
          commit("setProject", project);
          resolve(project);
        })
        .catch(error => {
          commit("snackbar/setErr", error, { root: true });
          reject(error);
        })
        .finally(() => {
          commit("setLoading", false);
        });
    });
  },
  writeProject({ commit }, payload) {
    commit("setLoading", true);
    const url = "/compose/";
    return axios
      .post(url, payload)
      .then(response => {
        const projects = response.data;
        commit("setProjects", projects);
        router.push({ name: "View Projects" });
        return true;
      })
      .catch(err => {
        commit("snackbar/setErr", err, { root: true });
        return false;
      })
      .finally(() => {
        commit("setLoading", false);
      });
  },
  async ProjectAction({ commit, dispatch }, { Name, Action }) {
    commit("setLoading", true);
    commit("setAction", Action);
    try {
      await runTrackedOperation(axios, { kind: "compose.action", resource: Name, action: Action }, {
        onUpdate: task => commit("setAction", task.phase),
      });
      if (Action !== "delete" && viewingDetails(Name)) await dispatch("readProject", Name);
      else await dispatch("_readProjects");
      await dispatch("apps/readApps", null, { root: true });
      commit("snackbar/setMessage", `${Name}: ${Action} completed.`, { root: true });
      return true;
    } catch (error) {
      commit("snackbar/setErr", error, { root: true });
      return false;
    } finally {
      commit("setLoading", false);
      commit("setAction", "");
    }
  },
  ProjectAppAction({ commit, dispatch }, { Project, Name, Action }) {
    commit("setLoading", true);
    commit("setAction", Action);
    const url = `/compose/${Project}/actions/${Action}/${Name}`;
    return axios
      .post(url)
      .then(async response => {
        if (viewingDetails(Project)) await dispatch("readProject", Project);
        else if (router.currentRoute?.value?.name !== "Project Details") commit("setProjects", response.data);
        await dispatch("apps/readApps", null, { root: true });
        commit("snackbar/setMessage", `${Name}: ${Action} completed.`, {
          root: true
        });
      })
      .catch(err => {
        commit("snackbar/setErr", err, { root: true });
      })
      .finally(() => {
        commit("setLoading", false);
        commit("setAction", "");
      });
  }
};

const getters = {
  getProjectByName(state) {
    return name => {
      return state.projects.find(x => x.name == name);
    };
  }
};

export default {
  namespaced: true,
  state,
  mutations,
  getters,
  actions
};
