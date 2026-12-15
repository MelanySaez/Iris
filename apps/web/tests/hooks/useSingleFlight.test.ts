// @vitest-environment jsdom
import { act, renderHook } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { useSingleFlight } from '../../src/hooks/useSingleFlight';

function deferred() {
  let resolve!: () => void;
  let reject!: (err: Error) => void;
  const promise = new Promise<void>((res, rej) => {
    resolve = res;
    reject = rej;
  });
  return { promise, resolve, reject };
}

describe('useSingleFlight', () => {
  it('drops a second request while the first is in flight, then accepts again', async () => {
    const { result } = renderHook(() => useSingleFlight());
    const first = deferred();
    const firstTask = vi.fn(() => first.promise);
    const secondTask = vi.fn(() => Promise.resolve());

    let running!: Promise<unknown>;
    act(() => {
      running = result.current.run(firstTask);
    });
    expect(result.current.busy).toBe(true);
    expect(result.current.isBusy()).toBe(true);
    await act(async () => {
      await result.current.run(secondTask);
    });
    expect(secondTask).not.toHaveBeenCalled();

    await act(async () => {
      first.resolve();
      await running;
    });
    expect(result.current.busy).toBe(false);
    await act(async () => {
      await result.current.run(secondTask);
    });
    expect(secondTask).toHaveBeenCalledTimes(1);
  });

  it('releases after a failed request and passes the error on', async () => {
    const { result } = renderHook(() => useSingleFlight());
    const failing = deferred();
    let running!: Promise<unknown>;
    act(() => {
      running = result.current.run(() => failing.promise);
    });
    await act(async () => {
      failing.reject(new Error('boom'));
      await expect(running).rejects.toThrow('boom');
    });
    expect(result.current.isBusy()).toBe(false);
    expect(result.current.busy).toBe(false);
  });
});
