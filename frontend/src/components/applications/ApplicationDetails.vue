<template>
  <section class="yp-page container-detail">
    <router-link :to="{ name: 'View Applications' }" class="container-detail__back">
      <v-icon size="18" aria-hidden="true">mdi-arrow-left</v-icon> Containers
    </router-link>

    <PageHeader :title="name">
      <template v-if="app" #subtitle>{{ app.Config?.Image }}</template>
      <template #actions>
        <v-btn variant="text" icon="mdi-refresh" aria-label="Refresh container" title="Refresh container" :loading="loading" @click="load" />
        <v-btn v-if="canManage && !protectedTarget" variant="tonal" class="text-none" prepend-icon="mdi-pencil-outline"
          :to="{ name: 'Edit', params: { appName: name } }">Edit container</v-btn>
        <v-menu v-if="actions.length || canManage">
          <template #activator="{ props }">
            <v-btn v-bind="props" icon="mdi-dots-horizontal" variant="outlined" aria-label="Container actions" />
          </template>
          <v-list density="compact">
            <v-list-item v-for="action in actions" :key="action.value" :prepend-icon="action.icon"
              :title="action.label" :disabled="busy" @click="handleAction(action.value)" />
            <v-list-item v-if="canManage" prepend-icon="mdi-download-outline" title="Download support bundle"
              @click="exportOpen = true" />
          </v-list>
        </v-menu>
      </template>
    </PageHeader>

    <v-progress-linear v-if="loading" indeterminate aria-label="Loading container" />
    <v-alert v-if="loadError" type="error" variant="tonal" class="mb-4">{{ loadError }}</v-alert>

    <template v-if="app">
      <div class="container-detail__facts">
        <span class="yp-chip" :class="app.State?.Status === 'running' ? 'run' : 'idle'">{{ app.State?.Status }}</span>
        <span v-if="protectedTarget" class="yp-chip info"><v-icon size="14">mdi-shield-outline</v-icon> YachtPlus infrastructure</span>
        <span v-if="app.short_id" class="yp-mono yp-muted">{{ app.short_id }}</span>
      </div>
      <nav class="container-detail__tabs" aria-label="Container details">
        <router-link v-for="tab in tabs" :key="tab.route" :to="{ name: tab.route, params: { appName: name } }"
          active-class="container-detail__tab--active" class="container-detail__tab">
          <v-icon size="18" aria-hidden="true">{{ tab.icon }}</v-icon> {{ tab.label }}
        </router-link>
      </nav>
      <p v-if="streamEnded" class="container-detail__stream yp-muted" role="status">
        Stream closed. Select Refresh to reconnect.
      </p>
      <div v-if="$route.name === 'Info' && canManage" class="container-detail__stream">
        <v-btn variant="text" size="small" :prepend-icon="sensitive ? 'mdi-eye-off-outline' : 'mdi-eye-outline'"
          :loading="sensitiveLoading" @click="toggleConfiguration">{{ sensitive ? 'Hide configuration' : 'Show configuration' }}</v-btn>
      </div>
      <router-view v-slot="{ Component }">
        <component :is="Component" :key="`${name}:${$route.name}`" v-bind="viewProps" />
      </router-view>
    </template>

    <v-dialog v-model="removeOpen" max-width="460">
      <v-card title="Remove container?">
        <v-card-text>{{ name }} will be removed. Named volumes are kept.</v-card-text>
        <v-card-actions>
          <v-btn :disabled="busy" @click="removeOpen = false">Cancel</v-btn>
          <v-spacer />
          <v-btn color="error" :loading="busy" @click="runAction('remove')">Remove container</v-btn>
        </v-card-actions>
      </v-card>
    </v-dialog>
    <v-dialog v-model="exportOpen" max-width="460">
      <v-card title="Download support bundle?">
        <v-card-text>The archive may contain secrets in configuration and logs. Review it before sharing.</v-card-text>
        <v-card-actions>
          <v-btn @click="exportOpen = false">Cancel</v-btn>
          <v-spacer />
          <v-btn color="primary" :href="`/api/apps/${encodeURIComponent(name)}/support`" download @click="exportOpen = false">Download</v-btn>
        </v-card-actions>
      </v-card>
    </v-dialog>
  </section>
</template>

<script>
import { mapActions } from "vuex";
import axios from "axios";
import PageHeader from "@/components/PageHeader.vue";
import { canOperate, isInfrastructure } from "@/utils/containerAccess";

const emptyStats = () => ({ time: [], cpu_percent: [], mem_percent: [], mem_current: [], mem_total: [] });

export default {
  components: { PageHeader },
  data: () => ({
    app: null, sensitive: null, sensitiveLoading: false, loading: false, loadError: "",
    processes: null, logs: [], stats: emptyStats(), stream: null, streamEnded: false,
    busy: false, removeOpen: false, exportOpen: false, generation: 0,
  }),
  computed: {
    name() { return this.$route.params.appName; },
    account() { return this.$store.state.auth?.account; },
    canManage() { return this.account?.is_superuser === true; },
    protectedTarget() { return isInfrastructure(this.app); },
    tabs() {
      const tabs = [
        { route: "Info", label: "Overview", icon: "mdi-information-outline" },
        { route: "Stats", label: "Metrics", icon: "mdi-chart-line" },
      ];
      if (this.canManage) tabs.push(
        { route: "Logs", label: "Logs", icon: "mdi-text-box-outline" },
        { route: "Processes", label: "Processes", icon: "mdi-format-list-bulleted" },
      );
      return tabs;
    },
    actions() {
      if (!this.app || this.protectedTarget) return [];
      const running = this.app.State?.Status === "running";
      return [
        running ? { value: "stop", label: "Stop", icon: "mdi-stop" } : { value: "start", label: "Start", icon: "mdi-play" },
        { value: "restart", label: "Restart", icon: "mdi-restart" },
        { value: "kill", label: "Force stop", icon: "mdi-stop-circle-outline" },
        { value: "remove", label: "Remove", icon: "mdi-delete-outline" },
      ].filter(action => canOperate(this.account, action.value) && (running || action.value !== "kill"));
    },
    viewProps() {
      if (this.$route.name === "Logs") return { app: this.app, logs: this.logs };
      if (this.$route.name === "Stats") return { app: this.app, stats: this.stats };
      if (this.$route.name === "Processes") return { app: this.app, processes: this.processes || { Titles: [], Processes: [] } };
      return { app: this.sensitive || this.app };
    },
  },
  watch: {
    "$route.fullPath": { immediate: true, handler() { if (this.name) this.load(); } },
    canManage(value) {
      if (!value) {
        this.sensitive = null;
        if (["Logs", "Processes"].includes(this.$route.name)) this.$router.replace({ name: "Info", params: { appName: this.name } });
      }
    },
  },
  beforeUnmount() { this.generation++; this.closeStream(); },
  methods: {
    ...mapActions({ readApp: "apps/readApp", appAction: "apps/AppAction" }),
    async load() {
      const generation = ++this.generation;
      if (this.app?.name !== this.name) this.app = null;
      this.closeStream();
      this.processes = null;
      this.sensitive = null;
      this.loadError = "";
      this.loading = true;
      const name = this.name;
      try {
        const app = await this.readApp(name);
        if (generation !== this.generation) return;
        this.app = app;
        if (this.$route.name === "Stats") this.openStream("stats");
        if (this.canManage && this.$route.name === "Logs") this.openStream("logs");
        if (this.canManage && this.$route.name === "Processes") {
          const { data } = await axios.get(`/apps/${encodeURIComponent(name)}/processes`);
          if (generation === this.generation) this.processes = data;
        }
      } catch {
        if (generation === this.generation) this.loadError = "Could not load container details.";
      } finally {
        if (generation === this.generation) this.loading = false;
      }
    },
    async toggleConfiguration() {
      if (this.sensitive) { this.sensitive = null; return; }
      const generation = this.generation;
      this.sensitiveLoading = true;
      try {
        const app = await this.readApp({ name: this.name, includeSensitive: true });
        if (generation === this.generation && this.canManage) this.sensitive = app;
      } catch {
        if (generation === this.generation) this.loadError = "Could not load the configuration.";
      } finally {
        this.sensitiveLoading = false;
      }
    },
    closeStream() {
      this.stream?.close();
      this.stream = null;
      this.streamEnded = false;
      this.logs = [];
      this.stats = emptyStats();
    },
    openStream(kind) {
      const stream = new EventSource(`/api/apps/${encodeURIComponent(this.name)}/${kind}`);
      this.stream = stream;
      const ended = () => {
        if (this.stream !== stream) return;
        stream.close();
        this.streamEnded = true;
      };
      stream.addEventListener("end", ended);
      stream.onerror = ended;
      stream.addEventListener("update", event => {
        if (this.stream !== stream) return;
        if (kind === "logs") {
          this.logs.push(event.data);
          if (this.logs.length > 10000) this.logs.shift();
        } else {
          try {
            const frame = JSON.parse(event.data);
            for (const key of Object.keys(this.stats)) {
              this.stats[key].push(frame[key]);
              if (this.stats[key].length > 300) this.stats[key].shift();
            }
          } catch { /* Skip a malformed frame. */ }
        }
      });
    },
    handleAction(action) {
      if (action === "remove") this.removeOpen = true;
      else this.runAction(action);
    },
    async runAction(action) {
      if (this.busy) return;
      this.busy = true;
      try {
        if (!await this.appAction({ Name: this.name, Action: action })) return;
        if (action === "remove") this.$router.push({ name: "View Applications" });
        else await this.load();
      } finally {
        this.busy = false;
      }
    },
  },
};
</script>

<style scoped>
.container-detail { max-width: 1440px; margin-inline: auto; }
.container-detail__back { display: inline-flex; align-items: center; gap: 6px; margin-bottom: 16px; color: var(--yp-muted); text-decoration: none; }
.container-detail__back:hover { color: var(--yp-accent); }
.container-detail__facts { display: flex; flex-wrap: wrap; align-items: center; gap: 10px; margin: -4px 0 18px; }
.container-detail__tabs { display: flex; gap: 4px; padding: 5px; background: var(--yp-bg-2); border: 1px solid var(--yp-border-soft); border-radius: var(--yp-radius-lg); overflow-x: auto; }
.container-detail__tab { display: inline-flex; flex: none; align-items: center; gap: 8px; min-height: 40px; padding: 0 14px; border-radius: var(--yp-radius-sm); color: var(--yp-muted); text-decoration: none; }
.container-detail__tab:hover { color: var(--yp-text); }
.container-detail__tab--active { color: var(--yp-accent); background: var(--yp-accent-soft); font-weight: 600; }
.container-detail__tab:focus-visible, .container-detail__back:focus-visible { outline: 2px solid var(--yp-accent); outline-offset: -2px; }
.container-detail__stream { margin: 12px 0 0; }
@media (max-width: 600px) {
  .container-detail__tabs { display: grid; grid-auto-flow: column; grid-auto-columns: minmax(0, 1fr); }
  .container-detail__tab { justify-content: center; padding-inline: 5px; font-size: 13px; }
  .container-detail__tab :deep(.v-icon) { display: none; }
}
</style>
