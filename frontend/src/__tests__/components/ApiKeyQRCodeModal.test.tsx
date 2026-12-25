import { describe, it, expect, vi } from 'vitest';
import jsQR from 'jsqr';
import { render } from '../utils';
import { ApiKeyQRCodeModal } from '../../components/ApiKeyQRCodeModal';
import { buildApiKeyQrPayload } from '../../utils/apiKeyQr';

/** Paint the SVG's modules onto a white bitmap with a quiet zone, as a camera would see it. */
function scan(svg: SVGSVGElement): string | undefined {
  const size = svg.viewBox?.baseVal?.width || Number(svg.getAttribute('viewBox')!.split(' ')[2]);
  const scale = 4;
  const quiet = 4;
  const width = (size + quiet * 2) * scale;
  const pixels = new Uint8ClampedArray(width * width * 4).fill(255);
  for (const [, col, row] of svg.querySelector('path')!.getAttribute('d')!.matchAll(/M(\d+) (\d+)h1v1h-1z/g)) {
    for (let y = 0; y < scale; y++) {
      for (let x = 0; x < scale; x++) {
        const at = (((Number(row) + quiet) * scale + y) * width + (Number(col) + quiet) * scale + x) * 4;
        pixels.fill(0, at, at + 3);
      }
    }
  }
  return jsQR(pixels, width, width)?.data;
}

describe('ApiKeyQRCodeModal', () => {
  it.each([
    ['http://192.168.1.20:8000', 'bb_0123456789abcdef'],
    ['https://bambuddy.example.com', `bb_${'aZ9-_'.repeat(20)}`],
  ])('draws a code that scans back to the address and key (%s)', (baseUrl, apiKey) => {
    const { container } = render(<ApiKeyQRCodeModal apiKey={apiKey} baseUrl={baseUrl} onClose={vi.fn()} />);

    const svg = container.querySelector<SVGSVGElement>('svg[shape-rendering="crispEdges"]')!;
    expect(scan(svg)).toBe(buildApiKeyQrPayload(baseUrl, apiKey));
  });
});
