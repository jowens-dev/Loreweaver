import React from 'react';
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { render, screen, fireEvent, cleanup, waitFor } from '@testing-library/react';
import { VIDEO_DECKS } from '../data/videoDecksData';
import CreatorLinkHub from '../components/CreatorLinkHub';
import DeckArchitect from '../DeckArchitect';
import { safeCopyToClipboard } from '../utils/clipboard';

vi.mock('../utils/clipboard', () => ({
  safeCopyToClipboard: vi.fn(() => Promise.resolve(true))
}));

function parseDeckQuantities(text) {
  const counts = new Map();
  let total = 0;
  for (const rawLine of text.split(/\r?\n/)) {
    const line = rawLine.trim();
    if (!line || line.startsWith('//')) continue;
    const m = line.match(/^(\d+)x?\s+(.+)$/);
    if (!m) throw new Error(`Unparseable deck line: ${line}`);
    const qty = Number(m[1]);
    const name = m[2]
      .replace(/\s*\[[^\]]+\]\s*$/, '')
      .replace(/\s*\*CMDR\*\s*$/i, '')
      .trim();
    counts.set(name, (counts.get(name) || 0) + qty);
    total += qty;
  }
  return { counts, total };
}

describe('CreatorLinkHub & VIDEO_DECKS Ep. 001 Mishra spotlight', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.spyOn(window, 'open').mockImplementation(() => null);
  });

  afterEach(() => {
    cleanup();
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
  });

  it('places Ep. 001 Mishra at VIDEO_DECKS[0] with verified 100-card exports and no nonbos', () => {
    expect(VIDEO_DECKS.length).toBeGreaterThanOrEqual(6);
    const featured = VIDEO_DECKS[0];

    expect(featured.id).toBe('bad-commander-rehab-ep001-mishra');
    expect(featured.commander).toBe('Mishra, Artificer Prodigy');
    expect(featured.edhrecRank).toBe('#22,722');
    expect(featured.totalCards).toBe(100);
    expect(featured.params.house_rules).toEqual(['no_combos']);
    expect(featured.budgetLabel).toMatch(/^\$\d+\.\d{2} \(<\$100 Budget\)$/);

    const priceMatch = featured.budgetLabel.match(/^\$(\d+\.\d{2})/);
    expect(Number(priceMatch[1])).toBeLessThan(100);

    const exportKeys = ['manapoolExport', 'moxfieldExport', 'archidektExport', 'decklistText'];
    const parsedMaps = exportKeys.map((key) => {
      const text = featured[key];
      expect(typeof text).toBe('string');
      const parsed = parseDeckQuantities(text);
      expect(parsed.total).toBe(100);
      expect(parsed.counts.get('Possibility Storm')).toBe(1);
      expect(parsed.counts.get('Blood Funnel')).toBe(1);
      return parsed.counts;
    });

    // All 4 exports must represent the exact same 100-card multiset
    const baseEntries = [...parsedMaps[0].entries()].sort();
    for (const m of parsedMaps.slice(1)) {
      expect([...m.entries()].sort()).toEqual(baseEntries);
    }

    const forbidden = [
      "Oketra's Monument",
      'Vexing Bauble',
      'Cephalid Shrine',
      "Vanquisher's Banner",
      'Rise of the Dark Realms',
      'Frost Titan',
      'Amulet of Safekeeping',
      'Shared Animosity',
      'Murder'
    ];
    for (const badCard of forbidden) {
      for (const m of parsedMaps) {
        expect(m.has(badCard)).toBe(false);
      }
    }
    expect(featured.desc.toLowerCase()).not.toContain('llm wrapper');

    // All 5 existing backlog decks remain preserved
    for (const existingId of [
      'belbe-budget',
      'esika-bridge',
      'zada-storm',
      'talion-taxes',
      'kozilek-eldrazi'
    ]) {
      expect(VIDEO_DECKS.some((d) => d.id === existingId)).toBe(true);
    }
  });

  it('renders Ep. 001 Mishra spotlight, exports, full 100-card disclosure, social links, and passes house_rules', async () => {
    const onOpenDeck = vi.fn();
    const onGoToBuilder = vi.fn();

    render(<CreatorLinkHub onOpenDeck={onOpenDeck} onGoToBuilder={onGoToBuilder} />);

    expect(screen.getByText("Today's Video Deck")).toBeTruthy();
    expect(screen.getByText('Bad Commander Rehab • Ep. 001')).toBeTruthy();
    expect(screen.getAllByText('Mishra, Artificer Prodigy').length).toBeGreaterThanOrEqual(1);
    expect(screen.getByText('EDHREC #22,722')).toBeTruthy();
    expect(screen.getByText('Bracket 3 • No Infinite Combos')).toBeTruthy();
    expect(screen.getByText(/5% affiliate, zero extra cost/i)).toBeTruthy();
    expect(screen.getByText(/Buy on Mana Pool — \$85\.19/i)).toBeTruthy();

    // YouTube & Instagram chips with safe external attributes
    const ytLink = screen.getByRole('link', { name: '@LoreweaverMTG' });
    expect(ytLink.getAttribute('href')).toBe('https://www.youtube.com/@LoreweaverMTG');
    expect(ytLink.getAttribute('target')).toBe('_blank');
    expect(ytLink.getAttribute('rel')).toBe('noopener noreferrer');

    const igLink = screen.getByRole('link', { name: '@loreweavermtg' });
    expect(igLink.getAttribute('href')).toBe('https://www.instagram.com/loreweavermtg');
    expect(igLink.getAttribute('target')).toBe('_blank');
    expect(igLink.getAttribute('rel')).toBe('noopener noreferrer');

    // Moxfield & Archidekt copy buttons + copied label transitions
    fireEvent.click(screen.getByRole('button', { name: /Copy Moxfield/i }));
    await waitFor(() => {
      expect(safeCopyToClipboard).toHaveBeenCalledWith(VIDEO_DECKS[0].moxfieldExport);
      expect(screen.getByRole('button', { name: /Copied Moxfield/i })).toBeTruthy();
    });

    fireEvent.click(screen.getByRole('button', { name: /Copy Archidekt/i }));
    await waitFor(() => {
      expect(safeCopyToClipboard).toHaveBeenCalledWith(VIDEO_DECKS[0].archidektExport);
      expect(screen.getByRole('button', { name: /Copied Archidekt/i })).toBeTruthy();
    });

    // Clipboard failure toast branch
    safeCopyToClipboard.mockResolvedValueOnce(false);
    fireEvent.click(screen.getByRole('button', { name: /Copy Moxfield/i }));
    await waitFor(() => {
      expect(screen.getByRole('status').textContent).toMatch(/Could not copy Moxfield/i);
    });

    // Expandable full 100-card list (open & close)
    const listToggle = screen.getByRole('button', { name: /View Full 100-Card List/i });
    expect(listToggle.getAttribute('aria-expanded')).toBe('false');
    fireEvent.click(listToggle);
    expect(listToggle.getAttribute('aria-expanded')).toBe('true');

    const fullListEl = document.getElementById('featured-deck-full-list');
    expect(fullListEl).toBeTruthy();
    expect(fullListEl.textContent).toContain('Possibility Storm');
    expect(fullListEl.textContent).toContain('Blood Funnel');

    fireEvent.click(screen.getByRole('button', { name: /Hide Full 100-Card List/i }));
    expect(document.getElementById('featured-deck-full-list')).toBeNull();

    // Open in builder passes house_rules: ['no_combos']
    const openBtn = screen.getByRole('button', { name: /View & Goldfish 100 Cards on Loreweaver/i });
    fireEvent.click(openBtn);
    expect(onOpenDeck).toHaveBeenCalledWith(
      expect.objectContaining({
        commander: 'Mishra, Artificer Prodigy',
        budget: 'budget',
        bracket: 3,
        house_rules: ['no_combos']
      })
    );

    // Budget (<$100) filter pill keeps Mishra/Belbe/Zada and hides Moderate Budget decks
    fireEvent.click(screen.getByRole('button', { name: 'Budget (<$100)' }));
    expect(screen.getByText('3 Decks')).toBeTruthy();
    expect(screen.getAllByText('Mishra, Artificer Prodigy').length).toBeGreaterThanOrEqual(2);
    expect(screen.queryByText('Esika, God of the Tree')).toBeNull();
    expect(screen.queryByText('Talion, the Kindly Lord')).toBeNull();
  });

  it('resets stale house_rules when DeckArchitect receives a subsequent deck without house_rules', async () => {
    const buildPayloads = [];
    vi.stubGlobal('fetch', vi.fn((url, opts) => {
      const urlStr = String(url);
      if (urlStr.includes('/api/build')) {
        buildPayloads.push(JSON.parse(opts.body));
        return Promise.resolve({
          ok: true,
          status: 200,
          json: () => Promise.resolve({
            commander: { name: 'Mock', color_identity: ['U'] },
            commanders: [],
            bracket: { tier: 3, name: 'Focused' },
            budget: 'budget',
            total_cards: 0,
            categories: { commander: [], ramp: [], draw: [], removal: [], win_con: [], synergy: [], lands: [] },
            stats: { total_price: 0, avg_cmc: 0, roles: {} },
            exports: {}
          })
        });
      }
      return Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve([]) });
    }));

    const { rerender } = render(
      <DeckArchitect
        initialParams={{
          commander: 'Mishra, Artificer Prodigy',
          bracket: 3,
          budget: 'budget',
          house_rules: ['no_combos']
        }}
        onClearInitialParams={() => {}}
      />
    );

    await waitFor(() => {
      expect(buildPayloads.length).toBe(1);
    });
    expect(buildPayloads[0].house_rules).toEqual(['no_combos']);

    // Switch to another backlog deck that omits house_rules (staying mounted)
    rerender(
      <DeckArchitect
        initialParams={{
          commander: 'Belbe, Corrupted Observer',
          bracket: 3,
          budget: 'ultra_budget',
          win_con: 'combat'
        }}
        onClearInitialParams={() => {}}
      />
    );

    await waitFor(() => {
      expect(buildPayloads.length).toBe(2);
    });
    expect(buildPayloads[1].commander).toBe('Belbe, Corrupted Observer');
    expect(buildPayloads[1].house_rules).toEqual([]);
  });
});
