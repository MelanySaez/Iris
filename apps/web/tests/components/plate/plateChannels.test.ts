import { describe, expect, it } from 'vitest';
import type { JobSnapshot } from '../../../src/types/types';
import { channelCutoutLoaded, plateJobRequest, uploadChannelUnavailable } from '../../../src/components/plate/plateChannels';

const job = (cutouts: Array<{ detector: number; channel?: number | null }>, upload: JobSnapshot['upload'] = null) =>
  ({ cutouts, upload } as unknown as JobSnapshot);

describe('plate channel availability', () => {
  it.each([undefined, null])('treats a detector cutout with channel %s as covering all of its channels', (channel) => {
    const level2 = job([{ detector: 3, channel }]);
    expect(channelCutoutLoaded(level2, 40)).toBe(true); // D3
    expect(channelCutoutLoaded(level2, 10)).toBe(false); // D1
  });

  it('requires the exact channel for per-channel cutouts (cube results)', () => {
    const cube = job([{ detector: 3, channel: 44 }]);
    expect(channelCutoutLoaded(cube, 44)).toBe(true);
    expect(channelCutoutLoaded(cube, 45)).toBe(false); // same detector, other plane
  });

  it('explains when an uploaded file does not cover a channel instead of querying Sky', () => {
    const upload = job([{ detector: 3 }], {
      filename: 'mine.fits', format: 'spherex_l2', detector: 3, extent_arcmin: 210, temporal_available: false,
    });
    expect(uploadChannelUnavailable(upload, 40)).toBeNull();
    expect(uploadChannelUnavailable(upload, 10)).toBe(
      'mine.fits is a detector D3 image: channel 10 belongs to detector D1. Load a D1 file or select the region in Sky.',
    );
    expect(uploadChannelUnavailable(job([{ detector: 3 }]), 10)).toBeNull(); // not an upload
  });
});

describe('plate follow-up job request', () => {
  const current = {
    id: 'job-current',
    region: { ra_deg: 10, dec_deg: -5, size_arcmin: 12 },
    products: ['image'],
  } as unknown as JobSnapshot;

  it('replaces the current job so Records keeps one selection for the region', () => {
    expect(plateJobRequest(current, { channels: [45], products: ['image'], mode: 'latest' })).toEqual({
      ra_deg: 10,
      dec_deg: -5,
      size_arcmin: 12,
      channels: [45],
      products: ['image'],
      mode: 'latest',
      replaces_job_id: 'job-current',
    });
  });
});
