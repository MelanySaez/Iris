// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen } from '@testing-library/react';
import { useState } from 'react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import type { JobFrame } from '../../../src/types/types';
import { EpochTimeline, ProviderTrace } from '../../../src/components/plate/EpochTimeline';

function frames(channel = 44): JobFrame[] {
  return [2, 5, 9].map((epoch) => ({
    channel, epoch, product: 'image', detector: 3, obs_id: `obs-${epoch}`,
    date_iso: `2025-01-${String(epoch).padStart(2, '0')}T00:00:00Z`, source: 'remote',
    width: 10, height: 10, url: '', slice_url: '', window_um: [2, 3], calibrated: true,
  }));
}
function Harness({ channel = 44 }: { channel?: number }) {
  const [epoch, setEpoch] = useState(2);
  return <><output aria-label="Selected epoch">{epoch}</output><EpochTimeline
    jobId="job-1" channel={channel} frames={frames(channel)} ready epoch={epoch}
    onSelect={setEpoch} onPlaybackStart={() => {}} /></>;
}

afterEach(() => { cleanup(); vi.useRealTimers(); });

describe('EpochTimeline', () => {
  it('steps through real epoch ids and plays all calibrated epochs at 500ms', () => {
    vi.useFakeTimers(); render(<Harness />);
    fireEvent.click(screen.getByRole('button', { name: 'Next epoch' }));
    expect(screen.getByLabelText('Selected epoch').textContent).toBe('5');
    fireEvent.click(screen.getByRole('button', { name: 'Play epochs' }));
    act(() => vi.advanceTimersByTime(500));
    expect(screen.getByLabelText('Selected epoch').textContent).toBe('9');
    act(() => vi.advanceTimersByTime(500));
    expect(screen.getByLabelText('Selected epoch').textContent).toBe('2');
    fireEvent.click(screen.getByRole('button', { name: 'Pause epochs' }));
    act(() => vi.advanceTimersByTime(1000));
    expect(screen.getByLabelText('Selected epoch').textContent).toBe('2');
    expect(screen.getByRole('link', { name: 'Download GIF' }).getAttribute('href'))
      .toBe('/api/jobs/job-1/animation.gif?channel_id=44');
  });

  it('pauses when the selected channel changes and cleans up its timer', () => {
    vi.useFakeTimers(); const view = render(<Harness />);
    fireEvent.click(screen.getByRole('button', { name: 'Play epochs' }));
    view.rerender(<Harness channel={45} />);
    expect(screen.getByRole('button', { name: 'Play epochs' })).toBeTruthy();
    const selected = screen.getByLabelText('Selected epoch').textContent;
    act(() => vi.advanceTimersByTime(1000));
    expect(screen.getByLabelText('Selected epoch').textContent).toBe(selected);
    view.unmount(); expect(vi.getTimerCount()).toBe(0);
  });

  it('plays approximate epochs labelled as uncalibrated, without a GIF export', () => {
    vi.useFakeTimers();
    let selected = 2;
    render(<EpochTimeline jobId="j" channel={44} frames={frames().map(f => ({ ...f, calibrated: false }))}
      ready epoch={2} onSelect={(e) => { selected = e; }} onPlaybackStart={() => {}} reason="Calibration unavailable" />);
    expect(screen.queryByRole('link', { name: 'Download GIF' })).toBeNull();
    const play = screen.getByRole('button', { name: 'Play epochs' });
    expect(play.hasAttribute('disabled')).toBe(false);
    expect(screen.getByText(/3 approximate epochs · WCS-WAVE, not calibrated/)).toBeTruthy();
    fireEvent.click(play);
    act(() => vi.advanceTimersByTime(500));
    expect(selected).toBe(5);
  });

  it('offers to load the epoch history when only one epoch is loaded', () => {
    const onLoadEpochs = vi.fn();
    render(<EpochTimeline jobId="j" channel={44} frames={frames().slice(0, 1).map(f => ({ ...f, calibrated: false }))}
      ready epoch={2} onSelect={() => {}} onPlaybackStart={() => {}} onLoadEpochs={onLoadEpochs} />);
    fireEvent.click(screen.getByRole('button', { name: 'Load epochs' }));
    expect(onLoadEpochs).toHaveBeenCalledTimes(1);
  });

  it('hides the epoch loader once several epochs are loaded or when none is offered', () => {
    const view = render(<EpochTimeline jobId="j" channel={44} frames={frames()} ready epoch={2}
      onSelect={() => {}} onPlaybackStart={() => {}} onLoadEpochs={() => {}} />);
    expect(screen.queryByRole('button', { name: 'Load epochs' })).toBeNull();
    view.rerender(<EpochTimeline jobId="j" channel={44} frames={frames().slice(0, 1)} ready epoch={2}
      onSelect={() => {}} onPlaybackStart={() => {}} />);
    expect(screen.queryByRole('button', { name: 'Load epochs' })).toBeNull();
  });

  it('plays only calibrated epochs when calibrated and approximate frames are mixed', () => {
    const mixed = frames().map(f => ({ ...f, calibrated: f.epoch !== 5 }));
    render(<EpochTimeline jobId="j" channel={44} frames={mixed} ready epoch={2}
      onSelect={() => {}} onPlaybackStart={() => {}} />);
    expect(screen.getByText(/2 calibrated epochs/)).toBeTruthy();
    expect(screen.getByRole('link', { name: 'Download GIF' })).toBeTruthy();
  });

  it('presents a cube frame as one combined image with no epochs to play', () => {
    const cube = frames().slice(0, 1).map(f => ({ ...f, epoch: 0, source: 'cube' as const, calibrated: false }));
    render(<EpochTimeline jobId="j" channel={44} frames={cube} ready epoch={0}
      onSelect={() => {}} onPlaybackStart={() => {}} reason="The cube has no temporal information." />);
    const chip = screen.getByRole('button', { pressed: true });
    expect(chip.textContent).toContain('DR1 All-Sky Cube (S3)');
    expect(chip.textContent).toContain('combined, no epochs');
    expect(screen.getByRole('button', { name: 'Play epochs' }).hasAttribute('disabled')).toBe(true);
    expect(screen.getByRole('button', { name: 'Next epoch' }).hasAttribute('disabled')).toBe(true);
    expect(screen.getByText('The cube has no temporal information.')).toBeTruthy();
  });

  it('explains a cube fallback event in the provider trace', () => {
    render(<ProviderTrace events={[{ stage: 'Using cube', at: 2, provider: 'S3 DR1 All-Sky Cube',
      event_type: 'cube_fallback', outcome: 'succeeded', fallback: true, coverage_state: 'cube_fallback',
      temporal_available: false, detail: 'Cube notice' }]} />);
    expect(screen.getByText(/Cube notice/)).toBeTruthy();
    expect(screen.getByText(/No temporal information/)).toBeTruthy();
    expect(screen.queryByText(/S3 fallback attempted/)).toBeNull();
  });

  it('shows provider failure and incomplete index coverage without claiming no observations', () => {
    render(<ProviderTrace events={[{ stage: 'IRSA failed', at: 1, provider: 'IRSA TAP',
      outcome: 'failed', detail: 'HTTP 502', fallback: true, coverage_state: 'unknown_not_indexed' }]} />);
    expect(screen.getByText(/HTTP 502/)).toBeTruthy();
    expect(screen.getByText(/not indexed/)).toBeTruthy();
    expect(screen.queryByText(/no observations/i)).toBeNull();
  });
});
