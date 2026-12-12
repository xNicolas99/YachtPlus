import { afterEach, expect, it, vi } from 'vitest';
import axios from 'axios';
import AppContent from './ApplicationDetailsComponents/AppContent.vue';
import AppStats from './ApplicationDetailsComponents/AppStats.vue';
import ApplicationsList from './ApplicationsList.vue';
import PercentLineChart from '../charts/PercentLineChart.vue';
import apps from '@/store/modules/apps';

vi.mock('axios', () => ({ default: { get: vi.fn() } }));
afterEach(() => {
  vi.useRealTimers();
  vi.clearAllMocks();
});

it('preserves empty values and every equals sign in configuration values', () => {
  expect(AppContent.methods.splitEnv(['FILTER=a=b==', 'EMPTY=', 'OTHER'])).toEqual([
    ['FILTER', 'a=b=='], ['EMPTY', ''], ['OTHER', ''],
  ]);
});

it('keeps gaps in memory statistics and lets the CPU axis grow beyond 100%', () => {
  const scale = autoScale => PercentLineChart.data.call({ autoScale }).options.scales.y;
  expect(scale(true).max).toBeUndefined();
  expect(scale(false).max).toBe(100);
  expect(AppStats.methods.peak([null, 240, 13])).toBe(240);
  expect(AppStats.methods.formatPercent(AppStats.methods.peak([null]))).toBe('—');
  expect(AppStats.methods.formatBytes(null)).toBe('—');
  expect(AppStats.methods.formatBytes(0)).toBe('0 Bytes');
});

it('recovers when the current request succeeds after the timeout', async () => {
  vi.useFakeTimers();
  const vm = { readApps: () => new Promise(resolve => setTimeout(() => resolve(true), 10100)) };
  const pending = ApplicationsList.methods.loadAppsWithTimeout.call(vm);
  await vi.advanceTimersByTimeAsync(10000);
  expect(vm.loadError).toBe(true);
  await vi.advanceTimersByTimeAsync(100);
  await pending;
  expect(vm.loadError).toBe(false);
});

it('ignores a previous response even when the adapter ignores cancellation', async () => {
  const commit = vi.fn();
  const vm = { readApps: payload => apps.actions.readApps({ commit }, payload) };
  let release;
  axios.get.mockReturnValueOnce(new Promise(resolve => { release = resolve; }))
    .mockResolvedValueOnce({ data: ['new'] });
  const first = ApplicationsList.methods.loadAppsWithTimeout.call(vm);
  const signal = vm.loadController.signal;
  await ApplicationsList.methods.loadAppsWithTimeout.call(vm);
  expect(signal.aborted).toBe(true);
  release({ data: ['old'] });
  await first;
  expect(vm.loadError).toBe(false);
  expect(commit.mock.calls.filter(([name]) => name === 'setApps')).toEqual([['setApps', ['new']]]);
});

it('accepts the null payload used by project actions', async () => {
  axios.get.mockResolvedValueOnce({ data: [] });
  expect(await apps.actions.readApps({ commit: vi.fn() }, null)).toBe(true);
});

it('reads details for a container named stats without requesting the event stream', async () => {
  axios.get.mockResolvedValueOnce({ data: { name: 'stats' } });
  await apps.actions.readApp({ commit: vi.fn() }, '/stats');
  expect(axios.get).toHaveBeenCalledWith('/apps/by-name/stats/details', undefined);
});
