<template>
  <section class="container-overview">
    <v-row>
      <v-col cols="12" md="5">
        <article class="yp-card">
          <h2 class="container-overview__title">Runtime</h2>
          <dl class="container-overview__facts">
            <div><dt>Started</dt><dd>{{ formatTimestamp(app.State?.StartedAt) }}</dd></div>
            <div v-if="app.State?.Status !== 'running'">
              <dt>Last stopped</dt><dd>{{ formatTimestamp(app.State?.FinishedAt) }}</dd>
            </div>
            <div v-if="app.State?.Status !== 'running' && app.State?.ExitCode != null">
              <dt>Exit code</dt><dd class="yp-mono">{{ app.State.ExitCode }}</dd>
            </div>
            <div v-if="app.State?.OOMKilled"><dt>Last stop</dt><dd>Out of memory</dd></div>
          </dl>
        </article>
      </v-col>
      <v-col cols="12" md="7">
        <v-card class="yp-card" flat>
          <h2 class="container-overview__title">Networking</h2>
          <v-tabs
            background-color="tabs"
            :show-arrows="$vuetify.display.smAndDown"
            show-arrows-on-hover
            v-model="network_tab"
          >
            <v-tab> Ports </v-tab>
            <v-tab> Networks </v-tab>
          </v-tabs>
          <v-window class="foreground" v-model="network_tab">
            <v-window-item>
              <v-card-text v-if="!ports.length" class="yp-muted">No ports are published.</v-card-text>
              <v-table v-else class="foreground px-0 text-center">
                <template v-slot:default>
                  <thead>
                    <tr>
                      <th
                        v-for="(label, index) in network_labels"
                        :key="index"
                        class="text-center"
                      >
                        {{ label }}
                      </th>
                    </tr>
                  </thead>
                  <tbody>
                    <tr
                      v-for="(port, index) in ports"
                      :key="index"
                    >
                      <td v-if="network_labels.includes('Label')">
                        {{
                          (app.Config.Labels || {})[`local.yacht.port.${port.hport}`]
                        }}
                      </td>
                      <td>{{ port.cport }}</td>
                      <td>{{ port.hip }}</td>
                      <td>
                        <v-chip v-if="portHref(port)" color="primary" label :href="portHref(port)"
                          target="_blank" rel="noopener noreferrer">
                          <v-icon size="small" class="mr-1">mdi-link-variant</v-icon>{{ port.hport }}
                        </v-chip>
                        <span v-else>{{ port.hport }}</span>
                      </td>
                    </tr>
                  </tbody>
                </template>
              </v-table>
            </v-window-item>
            <v-window-item>
              <v-table class="foreground px-0 text-center">
                <template v-slot:default>
                  <thead>
                    <tr>
                      <th class="text-center">Name</th>
                      <th
                        class="text-center"
                        v-if="app.State.Status == 'running'"
                      >
                        IP
                      </th>
                      <th
                        class="text-center"
                        v-if="app.State.Status == 'running'"
                      >
                        Gateway
                      </th>
                    </tr>
                  </thead>
                  <tbody>
                    <tr
                      v-for="(network, index) in app.NetworkSettings.Networks"
                      :key="index"
                    >
                      <td>
                        <router-link :to="{ name: 'Network Details', params: { networkid: network.NetworkID || index } }">
                          {{ index }}
                        </router-link>
                      </td>
                      <td v-if="app.State.Status == 'running'">
                        {{ network.IPAddress }}
                      </td>
                      <td v-if="app.State.Status == 'running'">
                        {{ network.Gateway }}
                      </td>
                    </tr>
                  </tbody>
                </template>
              </v-table>
            </v-window-item>
          </v-window>
        </v-card>
      </v-col>
      <v-col v-if="app.Config.Env?.length" cols="12" md="6">
        <v-card
          v-if="app.Config.Env"
          :class="{
            'mx-4 foreground': $vuetify.display.smAndDown,
            'ml-4 flex-grow-1 flex-shrink-0 foreground':
              $vuetify.display.mdAndUp
          }"
        >
          <v-card-title class="primary"> Environment </v-card-title>
          <v-table
            style="max-height: 500px;overflow-y: auto;"
            class="foreground px-0 text-center"
          >
            <template v-slot:default>
              <thead>
                <tr>
                  <th class="text-center">Variable</th>
                  <th class="text-center">Value</th>
                </tr>
              </thead>
              <tbody>
                <tr
                  v-for="(env, index) in splitEnv(app.Config.Env)"
                  :key="index"
                >
                  <td>{{ env[0] }}</td>
                  <td>{{ env[1] }}</td>
                </tr>
              </tbody>
            </template>
          </v-table>
        </v-card>
      </v-col>
      <v-col v-if="app.Mounts?.length" cols="12" md="6">
        <v-card
          :class="{
            'mx-4 foreground': $vuetify.display.smAndDown,
            'mr-4 flex-grow-0 flex-shrink-1 foreground':
              $vuetify.display.mdAndUp
          }"
        >
          <v-card-title class="primary"> Storage </v-card-title>
          <v-tabs background-color="tabs" show-arrows v-model="storage_tab">
            <v-tab v-for="(mount, index) in app.Mounts" :key="index">
              {{ mount.Destination }}
            </v-tab>
          </v-tabs>
          <v-window
            class="foreground"
            v-model="storage_tab"
            :show-arrows="$vuetify.display.smAndDown"
            show-arrows-on-hover
          >
            <v-window-item v-for="(mount, index) in app.Mounts" :key="index">
              <v-table id="storage_table" class="foreground">
                <template v-slot:default>
                  <tbody>
                    <tr v-for="(property, pindex) in mount" :key="pindex">
                      <td v-if="property">
                        {{ pindex }}
                      </td>
                      <td v-if="property">
                        {{ property }}
                      </td>
                    </tr>
                  </tbody>
                </template>
              </v-table>
            </v-window-item>
          </v-window>
        </v-card>
      </v-col>
      <v-col v-if="Object.keys(app.Config.Labels || {}).length" cols="12">
        <v-card
          :class="{
            'mx-4 foreground': $vuetify.display.smAndDown,
            'mx-4 flex-grow-0 flex-shrink-1 foreground':
              $vuetify.display.mdAndUp
          }"
        >
          <v-card-title class="primary">
            Labels
          </v-card-title>
          <v-table class="foreground px-0 text-center">
            <template v-slot:default>
              <thead>
                <tr>
                  <th class="text-center">Label</th>
                  <th class="text-center">Value</th>
                </tr>
              </thead>
              <tbody>
                <tr
                  v-for="(label, index) in Object.entries(app.Config.Labels || {})"
                  :key="index"
                >
                  <td>{{ label[0] }}</td>
                  <td>{{ label[1] }}</td>
                </tr>
              </tbody>
            </template>
          </v-table>
        </v-card>
      </v-col>
      <v-col
        md="6"
        xs="12"
        v-if="
          app.Args?.length ||
            (app.HostConfig.Devices && app.HostConfig.Devices.length) ||
            app.HostConfig.CapAdd
        "
      >
        <v-card
          :class="{
            'mx-4': $vuetify.display.smAndDown,
            'mr-4 flex-grow-0 flex-shrink-1': $vuetify.display.mdAndUp
          }"
        >
          <v-card-title class="primary"> Advanced </v-card-title>
          <v-tabs background-color="tabs" v-model="advanced_tab">
            <v-tab v-if="Array.isArray(app.Args) && app.Args.length"
              >Command</v-tab
            >
            <v-tab
              v-if="
                app.HostConfig.Devices &&
                  Array.isArray(app.HostConfig.Devices) &&
                  app.HostConfig.Devices.length
              "
              >Devices</v-tab
            >
            <v-tab v-if="app.HostConfig.Sysctls">Sysctls</v-tab>
            <v-tab v-if="app.HostConfig.CapAdd">Capabilities</v-tab>
          </v-tabs>
          <v-window class="foreground" v-model="advanced_tab">
            <v-window-item v-if="Array.isArray(app.Args) && app.Args.length">
              <v-list class="foreground">
                <v-list-item v-for="(arg, index) in app.Args" :key="index">
                  <div>
                    {{ arg }}
                  </div>
                </v-list-item>
              </v-list>
            </v-window-item>
            <v-window-item
              v-if="
                app.HostConfig.Devices &&
                  Array.isArray(app.HostConfig.Devices) &&
                  app.HostConfig.Devices.length
              "
            >
              {{ app.HostConfig.Devices }}
            </v-window-item>
            <v-window-item v-if="app.HostConfig.Sysctls">
              <v-table class="foreground">
                <template v-slot:default>
                  <thead>
                    <tr>
                      <th>Sysctl</th>
                      <th>Value</th>
                    </tr>
                  </thead>
                  <tbody>
                    <tr
                      v-for="(sysctl, index) in Object.keys(
                        app.HostConfig.Sysctls
                      )"
                      :key="index"
                    >
                      <td>
                        {{ sysctl }}
                      </td>
                      <td>
                        {{ app.HostConfig.Sysctls[sysctl] }}
                      </td>
                    </tr>
                  </tbody>
                </template>
              </v-table>
            </v-window-item>
            <v-window-item v-if="app.HostConfig.CapAdd">
              <v-list class="foreground">
                <v-list-item
                  v-for="(item, index) in app.HostConfig.CapAdd"
                  :key="index"
                >
                  <div>
                    {{ item }}
                  </div>
                </v-list-item>
              </v-list>
            </v-window-item>
          </v-window>
        </v-card>
      </v-col>
    </v-row>
  </section>
</template>

<script>
import { containerPortLink } from "@/utils/containerLinks";
export default {
  data() {
    return {
      host_ip: location.hostname,
      network_tab: 0,
      storage_tab: 0,
      advanced_tab: 0
    };
  },
  props: ["app"],
  computed: {
    ports() { return this.convPorts(this.app.ports); },
    network_labels() {
      const labels = this.app.Config.Labels || {};
      const columns = ["Container Port", "Host IP", "Host Port"];
      return this.ports.some(port => labels[`local.yacht.port.${port.hport}`]) ? ["Label", ...columns] : columns;
    }
  },
  methods: {
    formatTimestamp(value) {
      const date = new Date(value);
      return value && date.getFullYear() >= 1970 ? date.toLocaleString() : "—";
    },
    portHref(port) { return containerPortLink(port, window.location); },
    convPorts(data) {
      let o = [];
      for (var k in data) {
        if (data[k]) {
          o = o.concat(
            data[k].map(function(x) {
              return { cport: k, hip: x.HostIp, hport: x.HostPort };
            })
          );
        }
      }
      return o;
    },
    splitEnv(data) {
      const env = [];
      for (let index = 0; index < data.length; index++) {
        const [name, ...parts] = data[index].split("=");
        env.push([name, parts.join("=")]);
      }
      return env;
    }
  }
};
</script>

<style scoped>
.container-overview { margin-top: 16px; }
.container-overview__title { padding: 18px 18px 10px; font-size: 15px; font-weight: 650; }
.container-overview__facts { margin: 0; padding: 0 18px 8px; }
.container-overview__facts > div { display: flex; justify-content: space-between; gap: 12px; padding: 12px 0; }
.container-overview__facts > div + div { border-top: 1px solid var(--yp-border-soft); }
.container-overview__facts dt { color: var(--yp-muted); }
.container-overview__facts dd { margin: 0; text-align: right; overflow-wrap: anywhere; }

.AppLabel {
  white-space: nowrap;
  text-overflow: ellipsis;
  overflow: hidden;
}
</style>
