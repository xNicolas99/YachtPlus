export function isInfrastructure(container) {
  const labels = container?.Config?.Labels ?? container?.Labels ?? {};
  return ["application", "docker-proxy", "fail2ban"].includes(labels["local.yachtplus.infrastructure"])
    || labels["local.yachtplus.update-worker"] === "true";
}

export function canOperate(account, action) {
  if (account?.is_superuser) return true;
  const permission = {
    start: "perm_start",
    unpause: "perm_start",
    stop: "perm_stop",
    pause: "perm_stop",
    restart: "perm_restart",
    kill: "perm_delete",
    remove: "perm_delete",
  }[action];

  if (action === "update") return !!(account?.perm_start && account?.perm_restart);
  return !!(permission && account?.[permission]);
}

export function primaryContainerAction(status) {
  if (status === "paused") return { value: "unpause", label: "Resume", icon: "mdi-play-pause" };
  if (status === "running") return { value: "stop", label: "Stop", icon: "mdi-stop" };
  return { value: "start", label: "Start", icon: "mdi-play" };
}
