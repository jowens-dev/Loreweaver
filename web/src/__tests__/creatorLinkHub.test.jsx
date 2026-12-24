import React from 'react';
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { render, screen, fireEvent, cleanup, waitFor } from '@testing-library/react';
import { VIDEO_DECKS } from '../data/videoDecksData';
import { getFeaturedDeck, getNewYorkDateString } from '../utils/featuredDeck';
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

describe('CreatorLinkHub & VIDEO_DECKS Ep. 003 Axelrod spotlight', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.useFakeTimers({ toFake: ['Date'] });
    vi.setSystemTime(new Date('2026-12-24T15:00:00Z')); // 10:00 AM EST Dec 24, 2026
    vi.spyOn(window, 'open').mockImplementation(() => null);
  });

  afterEach(() => {
    cleanup();
    vi.useRealTimers();
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
  });

  it('places Ep. 003 Axelrod at VIDEO_DECKS[0] with verified 100-card exports, recorded copy, and preserved backlog', () => {
    expect(VIDEO_DECKS.length).toBeGreaterThanOrEqual(8);
    const featured = VIDEO_DECKS[0];

    expect(featured.id).toBe('bad-commander-rehab-ep003-axelrod');
    expect(featured.commander).toBe('Axelrod Gunnarson');
    expect(featured.edhrecRank).toBe('#30,035');
    expect(featured.bracket).toBe(2);
    expect(featured.totalCards).toBe(100);
    expect(featured.params).toEqual({
      commander: 'Axelrod Gunnarson',
      bracket: 2,
      budget: 'ultra_budget',
      win_con: 'combat',
      house_rules: ['no_combos']
    });
    expect(featured.budgetLabel).toMatch(/^\$29\.83\b/);
    const priceMatch = featured.budgetLabel.match(/^\$(\d+\.\d{2})/);
    expect(Number(priceMatch[1])).toBeLessThan(50);
    expect(featured.manapoolButtonLabel).toContain('$23.04');
    expect(featured.manapoolButtonLabel.toLowerCase()).toContain('before shipping/tax');

    expect(featured.desc).toContain('at time of recording ($29.83)');
    expect(featured.desc).toContain('$23.04');
    expect(featured.desc.toLowerCase()).toContain('affiliate proceeds go to keeping the app free, at zero extra cost to you');
    expect(featured.desc.toLowerCase()).not.toContain('llm wrapper');
    expect(featured.desc).not.toContain('%');

    const requiredPayoffs = [
      "Gorgon's Head",
      'Gorgon Flail',
      'Falthis, Shadowcat Familiar',
      'Rune of Mortality',
      'Fire Whip',
      'Pathway Arrows',
      'Arc Spitter',
      'Zulaport Cutthroat',
      'Mayhem Devil',
      'Witch of the Moors'
    ];
    const requiredWinCons = [
      'Combat Celebrant',
      'Port Razer',
      'Butcher of Malakir',
      'Witch of the Moors'
    ];

    const exportKeys = ['manapoolExport', 'moxfieldExport', 'archidektExport', 'decklistText'];
    const parsedMaps = exportKeys.map((key) => {
      const text = featured[key];
      expect(typeof text).toBe('string');
      const parsed = parseDeckQuantities(text);
      expect(parsed.total).toBe(100);
      for (const card of requiredPayoffs) {
        expect(parsed.counts.get(card)).toBe(1);
      }
      for (const card of requiredWinCons) {
        expect(parsed.counts.get(card)).toBe(1);
      }
      return parsed.counts;
    });

    // All 4 exports must represent the exact same 100-card multiset
    const baseEntries = [...parsedMaps[0].entries()].sort();
    for (const m of parsedMaps.slice(1)) {
      expect([...m.entries()].sort()).toEqual(baseEntries);
    }

    // Ep. 002 Akuta, Ep. 001 Mishra, and all 5 existing backlog decks remain preserved
    for (const existingId of [
      'bad-commander-rehab-ep002-akuta',
      'bad-commander-rehab-ep001-mishra',
      'belbe-budget',
      'esika-bridge',
      'zada-storm',
      'talion-taxes',
      'kozilek-eldrazi'
    ]) {
      expect(VIDEO_DECKS.some((d) => d.id === existingId)).toBe(true);
    }
  });

  it('renders Ep. 003 Axelrod spotlight, exports, full 100-card disclosure, affiliate wording without percentages, and passes house_rules', async () => {
    const onOpenDeck = vi.fn();
    const onGoToBuilder = vi.fn();

    const { container } = render(<CreatorLinkHub onOpenDeck={onOpenDeck} onGoToBuilder={onGoToBuilder} />);

    expect(screen.getByText("Today's Video Deck")).toBeTruthy();
    expect(screen.getByText('Bad Commander Rehab • Ep. 003')).toBeTruthy();
    expect(screen.getAllByText('Axelrod Gunnarson').length).toBeGreaterThanOrEqual(1);
    expect(screen.getByText('EDHREC #30,035')).toBeTruthy();
    expect(screen.getByText('Bracket 2 • No Infinite Combos')).toBeTruthy();
    expect(screen.getAllByText(/\$29\.83 Market \(<\$50 Ultra Budget\)/i).length).toBeGreaterThanOrEqual(1);
    expect(screen.getByText(/Buy on Mana Pool — \$23\.04 on Mana Pool \(before shipping\/tax\)/i)).toBeTruthy();
    expect(screen.getAllByText(/affiliate proceeds go to keeping the app free, at zero extra cost to you/i).length).toBeGreaterThanOrEqual(1);

    // Zero hardcoded "5%" or affiliate percentage claims anywhere in rendered DOM
    expect(container.innerHTML).not.toContain('5%');
    expect(container.innerHTML).not.toMatch(/\b\d+%\s*(affiliate|supports|commission|off|savings?)/i);

    // Mana Pool buy button opens preloaded affiliate checkout URL
    const buyBtn = screen.getByRole('button', { name: /Buy on Mana Pool — \$23\.04/i });
    fireEvent.click(buyBtn);
    await waitFor(() => {
      expect(safeCopyToClipboard).toHaveBeenCalledWith(VIDEO_DECKS[0].manapoolExport);
      expect(window.open).toHaveBeenCalledWith(
        expect.stringMatching(/^https:\/\/manapool\.com\/add-deck\?ref=loreweaver&deck=/),
        '_blank',
        'noopener,noreferrer'
      );
    });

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
    for (const card of ["Gorgon's Head", 'Gorgon Flail', 'Fire Whip', 'Zulaport Cutthroat', 'Witch of the Moors']) {
      expect(fullListEl.textContent).toContain(card);
    }

    fireEvent.click(screen.getByRole('button', { name: /Hide Full 100-Card List/i }));
    expect(document.getElementById('featured-deck-full-list')).toBeNull();

    // Open in builder passes Axelrod params with house_rules: ['no_combos']
    const openBtn = screen.getByRole('button', { name: /View & Goldfish 100 Cards on Loreweaver/i });
    fireEvent.click(openBtn);
    expect(onOpenDeck).toHaveBeenCalledWith(
      expect.objectContaining({
        commander: 'Axelrod Gunnarson',
        budget: 'ultra_budget',
        bracket: 2,
        win_con: 'combat',
        house_rules: ['no_combos']
      })
    );

    // Budget (<$100) filter pill keeps Ep.001-010 + Belbe/Zada (12 decks) and hides Moderate Budget decks
    fireEvent.click(screen.getByRole('button', { name: 'Budget (<$100)' }));
    expect(screen.getByText('12 Decks')).toBeTruthy();
    expect(screen.getAllByText('Axelrod Gunnarson').length).toBeGreaterThanOrEqual(2);
    expect(screen.getAllByText('Akuta, Born of Ash').length).toBeGreaterThanOrEqual(1);
    expect(screen.getAllByText('Mishra, Artificer Prodigy').length).toBeGreaterThanOrEqual(1);
    expect(screen.getAllByText('Hallar, the Firefletcher').length).toBeGreaterThanOrEqual(1);
    expect(screen.getAllByText('Iname as One').length).toBeGreaterThanOrEqual(1);
    expect(screen.queryByText('Esika, God of the Tree')).toBeNull();
    expect(screen.queryByText('Talion, the Kindly Lord')).toBeNull();
  });

  it('auto-flips featured deck at America/New_York midnight and validates Ep.004-010 backlog metadata', () => {
    expect(VIDEO_DECKS.length).toBe(15);
    const prerecorded = [
      ['bad-commander-rehab-ep004-belbe', '2026-12-25', 'Dec 25, 2026', '$37.85', '$26.32'],
      ['bad-commander-rehab-ep005-iname-as-one', '2026-12-26', 'Dec 26, 2026', '$32.64', '$24.42'],
      ['bad-commander-rehab-ep006-kiyomaro', '2026-12-27', 'Dec 27, 2026', '$35.18', '$28.70'],
      ['bad-commander-rehab-ep007-hallar', '2026-12-28', 'Dec 28, 2026', '$28.94', '$25.45'],
      ['bad-commander-rehab-ep008-soramaro', '2026-12-29', 'Dec 29, 2026', '$42.85', '$33.55'],
      ['bad-commander-rehab-ep009-tymaret', '2026-12-30', 'Dec 30, 2026', '$36.35', '$28.95'],
      ['bad-commander-rehab-ep010-sekki', '2026-12-31', 'Dec 31, 2026', '$31.86', '$24.65'],
    ];

    for (const [id, rdate, rlabel, mkt, mp] of prerecorded) {
      const deck = VIDEO_DECKS.find((d) => d.id === id);
      expect(deck).toBeTruthy();
      expect(deck.releaseDate).toBe(rdate);
      expect(deck.releaseDateLabel).toBe(rlabel);
      expect(deck.bracket).toBe(2);
      expect(deck.params.budget).toBe('ultra_budget');
      expect(deck.params.house_rules).toEqual(['no_combos']);
      expect(deck.budgetLabel).toContain(mkt);
      expect(deck.manapoolButtonLabel).toContain(mp);
      expect(deck.manapoolButtonLabel.toLowerCase()).toContain('before shipping/tax');
      expect(deck.desc).toContain('market at time of recording (Dec 24, 2026)');
      expect(deck.desc.toLowerCase()).toContain('affiliate proceeds go to keeping the app free, at zero extra cost to you');
      expect(deck.desc).not.toContain('%');
      for (const k of ['manapoolExport', 'moxfieldExport', 'archidektExport', 'decklistText']) {
        expect(deck[k]).not.toContain('Haunted House');
        expect(parseDeckQuantities(deck[k]).total).toBe(100);
      }
    }
    expect(VIDEO_DECKS.find((d) => d.id === 'bad-commander-rehab-ep007-hallar').edhrecRank).toBe('#21,000');
    expect(VIDEO_DECKS.find((d) => d.id === 'bad-commander-rehab-ep010-sekki').manapoolExport).toContain('38 Forest');

    // Timezone rollover checks (EST = UTC-5 in December)
    expect(getNewYorkDateString(new Date('2026-12-25T04:59:59Z'))).toBe('2026-12-24');
    expect(getFeaturedDeck(VIDEO_DECKS, new Date('2026-12-25T04:59:59Z')).id).toBe('bad-commander-rehab-ep003-axelrod');
    expect(getNewYorkDateString(new Date('2026-12-25T05:00:00Z'))).toBe('2026-12-25');
    expect(getFeaturedDeck(VIDEO_DECKS, new Date('2026-12-25T05:00:00Z')).id).toBe('bad-commander-rehab-ep004-belbe');
    expect(getFeaturedDeck(VIDEO_DECKS, new Date('2026-12-26T05:00:00Z')).id).toBe('bad-commander-rehab-ep005-iname-as-one');
    expect(getFeaturedDeck(VIDEO_DECKS, new Date('2026-12-27T05:00:00Z')).id).toBe('bad-commander-rehab-ep006-kiyomaro');
    expect(getFeaturedDeck(VIDEO_DECKS, new Date('2026-12-28T05:00:00Z')).id).toBe('bad-commander-rehab-ep007-hallar');
    expect(getFeaturedDeck(VIDEO_DECKS, new Date('2026-12-29T05:00:00Z')).id).toBe('bad-commander-rehab-ep008-soramaro');
    expect(getFeaturedDeck(VIDEO_DECKS, new Date('2026-12-30T05:00:00Z')).id).toBe('bad-commander-rehab-ep009-tymaret');
    expect(getFeaturedDeck(VIDEO_DECKS, new Date('2026-12-31T05:00:00Z')).id).toBe('bad-commander-rehab-ep010-sekki');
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
