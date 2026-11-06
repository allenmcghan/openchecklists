/**
 * Tests for airport API worker endpoints
 * Run with: cd worker && npm test
 */

import { describe, it, expect, beforeEach, jest } from '@jest/globals';

// Mock Cloudflare fetch globally for testing
const mockFetch = jest.fn();
global.fetch = mockFetch;

// Mock caches API
global.caches = {
  default: {
    match: jest.fn(),
    put: jest.fn(),
  },
};

// Import worker logic
import worker from './airport-api.js';

describe('Airport API Worker', () => {
  beforeEach(() => {
    mockFetch.mockReset();
    global.caches.default.match.mockClear();
    global.caches.default.put.mockClear();
  });

  it('should return 404 for invalid routes', async () => {
    const request = new Request('http://localhost/invalid', { method: 'GET' });
    const response = await worker.fetch(request);
    expect(response.status).toBe(404);
  });

  describe('Weather endpoint', () => {
    it('requests current AWC JSON and returns actual observation and forecast', async () => {
      mockFetch.mockResolvedValueOnce(new Response(JSON.stringify([
        { rawOb: 'KJFK 061251Z 07004KT 10SM CLR 17/16 A2985' },
      ])));
      mockFetch.mockResolvedValueOnce(new Response(JSON.stringify([
        { rawTAF: 'TAF KJFK 061130Z 0612/0718 07004KT P6SM SCT020' },
      ])));
      global.caches.default.match.mockResolvedValueOnce(null);
      const response = await worker.fetch(new Request('https://openchecklists.net/api/airport/KJFK/weather'));
      const data = await response.json();
      expect(data.metar).toBe('KJFK 061251Z 07004KT 10SM CLR 17/16 A2985');
      expect(data.taf).toBe('TAF KJFK 061130Z 0612/0718 07004KT P6SM SCT020');
      for (const [url, options] of mockFetch.mock.calls) {
        expect(new URL(url).searchParams.get('format')).toBe('json');
        expect(options.headers['User-Agent']).toContain('OpenChecklists');
      }
    });

    it('returns empty weather when AWC has no reports', async () => {
      mockFetch.mockResolvedValueOnce(new Response(null, { status: 204 }));
      mockFetch.mockResolvedValueOnce(new Response(null, { status: 204 }));
      global.caches.default.match.mockResolvedValueOnce(null);
      const response = await worker.fetch(new Request('https://openchecklists.net/api/airport/KJFK/weather'));
      expect(response.status).toBe(200);
      expect((await response.json()).metar).toBe('No METAR available');
    });

    it('should return JSON with metar field for valid airport', async () => {
      // Mock aviationweather.gov response
      mockFetch.mockResolvedValueOnce(
        new Response(
          JSON.stringify({
            results: [
              {
                raw_text: 'KJFK 121851Z 31008KT 10SM FEW250 23/14 A3012',
              },
            ],
          }),
          { status: 200 }
        )
      );
      mockFetch.mockResolvedValueOnce(
        new Response(JSON.stringify({ results: [{ raw_text: 'KJFK TAF' }] }), { status: 200 })
      );

      global.caches.default.match.mockResolvedValueOnce(null); // Cache miss

      const request = new Request('http://localhost/api/airport/KJFK/weather', {
        method: 'GET',
      });
      const response = await worker.fetch(request);

      expect(response.status).toBe(200);
      const data = await response.json();
      expect(data.ident).toBe('KJFK');
      expect(data.metar).toBeDefined();
      expect(data.timestamp).toBeDefined();
      expect(response.headers.get('Access-Control-Allow-Origin')).toBe('*');
    });

    it('should handle 3-letter airport codes (JFK -> KJFK)', async () => {
      mockFetch.mockResolvedValueOnce(
        new Response(
          JSON.stringify({
            results: [
              {
                raw_text: 'KJFK 121851Z 31008KT 10SM FEW250 23/14 A3012',
              },
            ],
          }),
          { status: 200 }
        )
      );
      mockFetch.mockResolvedValueOnce(
        new Response(JSON.stringify({ results: [{ raw_text: 'KJFK TAF' }] }), { status: 200 })
      );

      global.caches.default.match.mockResolvedValueOnce(null);

      const request = new Request('http://localhost/api/airport/JFK/weather', {
        method: 'GET',
      });
      const response = await worker.fetch(request);

      expect(response.status).toBe(200);
      const data = await response.json();
      expect(data.ident).toBe('JFK');
    });

    it('should return error on timeout', async () => {
      mockFetch.mockImplementationOnce(() => {
        throw new Error('AbortError: The operation was aborted.');
      });

      global.caches.default.match.mockResolvedValueOnce(null);

      const request = new Request('http://localhost/api/airport/KJFK/weather', {
        method: 'GET',
      });
      const response = await worker.fetch(request);

      expect(response.status).toBe(503);
      const data = await response.json();
      expect(data.error).toBeDefined();
      expect(data.timestamp).toBeDefined();
    });

    it('should cache weather responses', async () => {
      mockFetch.mockResolvedValueOnce(
        new Response(
          JSON.stringify({
            results: [
              {
                raw_text: 'KJFK 121851Z 31008KT 10SM FEW250 23/14 A3012',
              },
            ],
          }),
          { status: 200 }
        )
      );
      mockFetch.mockResolvedValueOnce(
        new Response(JSON.stringify({ results: [{ raw_text: 'KJFK TAF' }] }), { status: 200 })
      );

      global.caches.default.match.mockResolvedValueOnce(null);

      const request = new Request('http://localhost/api/airport/KJFK/weather', {
        method: 'GET',
      });
      await worker.fetch(request);

      expect(global.caches.default.put).toHaveBeenCalled();
    });
  });

  describe('NOTAMs endpoint', () => {
    it('should return JSON with empty notams array', async () => {
      const request = new Request('http://localhost/api/airport/KJFK/notams', {
        method: 'GET',
      });
      const response = await worker.fetch(request);

      expect(response.status).toBe(200);
      const data = await response.json();
      expect(data.ident).toBe('KJFK');
      expect(Array.isArray(data.notams)).toBe(true);
      expect(data.timestamp).toBeDefined();
      expect(response.headers.get('Access-Control-Allow-Origin')).toBe('*');
    });
  });

  describe('Airspace endpoint', () => {
    it('should return JSON with airspace class', async () => {
      const request = new Request('http://localhost/api/airport/KJFK/airspace', {
        method: 'GET',
      });
      const response = await worker.fetch(request);

      expect(response.status).toBe(200);
      const data = await response.json();
      expect(data.ident).toBe('KJFK');
      expect(data.airspace_class).toBeDefined();
      expect(Array.isArray(data.moas)).toBe(true);
      expect(data.timestamp).toBeDefined();
      expect(response.headers.get('Access-Control-Allow-Origin')).toBe('*');
    });
  });

  describe('Fuel endpoint', () => {
    it('should return JSON with fuel types and prices when FAA data available', async () => {
      // Mock FAA fuel prices fetch
      mockFetch.mockResolvedValueOnce(
        new Response(
          `STATE,AVGAS/GALS,JETFUEL/GALS
ALABAMA,5.68,4.87
NEW YORK,5.75,4.92
CALIFORNIA,5.82,5.01`,
          { status: 200 }
        )
      );

      global.caches.default.match.mockResolvedValueOnce(null); // Cache miss

      const request = new Request('http://localhost/api/airport/KJFK/fuel', {
        method: 'GET',
      });
      const response = await worker.fetch(request);

      expect(response.status).toBe(200);
      const data = await response.json();
      expect(data.ident).toBe('KJFK');
      expect(Array.isArray(data.fuel_types)).toBe(true);
      expect(data.fuel_types).toContain('100LL');
      expect(data.fuel_types).toContain('Jet-A');
      expect(data.timestamp).toBeDefined();
      expect(response.headers.get('Access-Control-Allow-Origin')).toBe('*');
      // For KJFK (New York), should have prices
      expect(data.prices).toBeDefined();
      if (data.prices) {
        expect(data.prices['100LL']).toBeDefined();
        expect(data.prices['Jet-A']).toBeDefined();
      }
    });

    it('should return fuel types with null prices when FAA data unavailable', async () => {
      mockFetch.mockRejectedValueOnce(new Error('Fetch failed'));

      global.caches.default.match.mockResolvedValueOnce(null);

      const request = new Request('http://localhost/api/airport/KJFK/fuel', {
        method: 'GET',
      });
      const response = await worker.fetch(request);

      expect(response.status).toBe(200);
      const data = await response.json();
      expect(data.ident).toBe('KJFK');
      expect(Array.isArray(data.fuel_types)).toBe(true);
      expect(data.timestamp).toBeDefined();
      expect(data.note).toBeDefined();
    });

    it('should cache fuel responses', async () => {
      mockFetch.mockResolvedValueOnce(
        new Response(
          `STATE,AVGAS/GALS,JETFUEL/GALS
ALABAMA,5.68,4.87`,
          { status: 200 }
        )
      );

      global.caches.default.match.mockResolvedValueOnce(null);

      const request = new Request('http://localhost/api/airport/KJFK/fuel', {
        method: 'GET',
      });
      await worker.fetch(request);

      expect(global.caches.default.put).toHaveBeenCalled();
    });
  });

  describe('CORS headers', () => {
    it('should set correct CORS headers on all endpoints', async () => {
      const endpoints = ['weather', 'notams', 'airspace', 'fuel'];

      for (const endpoint of endpoints) {
        const request = new Request(`http://localhost/api/airport/KJFK/${endpoint}`, {
          method: 'GET',
        });
        const response = await worker.fetch(request);

        expect(response.headers.get('Access-Control-Allow-Origin')).toBe('*');
        expect(response.headers.get('Content-Type')).toMatch(/application\/json/);
      }
    });
  });

  describe('Invalid airport codes', () => {
    it('should return 404 for invalid airport code format', async () => {
      const request = new Request('http://localhost/api/airport/K/weather', {
        method: 'GET',
      });
      const response = await worker.fetch(request);

      expect(response.status).toBe(404);
    });

    it('should return 404 for code with special characters', async () => {
      const request = new Request('http://localhost/api/airport/KJ%21FK/weather', {
        method: 'GET',
      });
      const response = await worker.fetch(request);

      expect(response.status).toBe(404);
    });
  });
});
