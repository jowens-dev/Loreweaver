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

describe('CreatorLinkHub & VIDEO_DECKS Ep. 002 Akuta spotlight', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.spyOn(window, 'open').mockImplementation(() => null);
  });

  afterEach(() => {
    cleanup();
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
  });

  it('places Ep. 002 Akuta at VIDEO_DECKS[0] with verified 100-card exports, corrected Oracle copy, and preserved backlog', () => {
    expect(VIDEO_DECKS.length).toBeGreaterThanOrEqual(7);
    const featured = VIDEO_DECKS[0];

    expect(featured.id).toBe('bad-commander-rehab-ep002-akuta');
    expect(featured.commander).toBe('Akuta, Born of Ash');
    expect(featured.edhrecRank).toBe('#23,658');
    expect(featured.bracket).toBe(2);
    expect(featured.totalCards).toBe(100);
    expect(featured.params).toEqual({
      commander: 'Akuta, Born of Ash',
      bracket: 2,
      budget: 'ultra_budget',
      win_con: 'combat',
      house_rules: ['no_combos']
    });
    expect(featured.budgetLabel).toMatch(/^\$28\.44\b/);
    const priceMatch = featured.budgetLabel.match(/^\$(\d+\.\d{2})/);
    expect(Number(priceMatch[1])).toBeLessThan(50);
    expect(featured.manapoolButtonLabel).toContain('$21.83');
    expect(featured.manapoolButtonLabel.toLowerCase()).toContain('before shipping/tax');

    const expectedDesc =
      "Akuta, Born of Ash — Bad Commander Rehab Ep. 002 • Bracket 2. She only returns if your hand is fuller than every opponent's — so the deck drains their hands with discard while keeping yours full: Megrim, Raiders' Wake, Fell Specter, Sangromancer, Ivory Tower, Empyrial Plate, Psychosis Crawler. Prices in the video are market prices at time of recording ($28.44); on Mana Pool (affiliate link) this list currently baskets below market at $21.83 before shipping/tax — affiliate proceeds go to keeping the app free, at zero extra cost to you.";
    expect(featured.desc).toBe(expectedDesc);
    expect(featured.desc.toLowerCase()).not.toContain('llm wrapper');
    expect(featured.desc.toLowerCase()).not.toContain('emptiest');
    expect(featured.desc).not.toContain('%');

    const requiredPayoffs = [
      'Megrim',
      "Raiders' Wake",
      'Fell Specter',
      'Sangromancer',
      'Faith of the Devoted',
      'Ivory Tower',
      'Empyrial Plate',
      'Psychosis Crawler'
    ];
    const requiredWinCons = [
      'Clackbridge Troll',
      'Gorgon Recluse',
      'Archfiend of Ifnir',
      'Voldaren Pariah // Abolisher of Bloodlines'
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

    // Ep. 001 Mishra and all 5 existing backlog decks remain preserved
    for (const existingId of [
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

  it('renders Ep. 002 Akuta spotlight, exports, full 100-card disclosure, affiliate wording without percentages, and passes house_rules', async () => {
    const onOpenDeck = vi.fn();
    const onGoToBuilder = vi.fn();

    const { container } = render(<CreatorLinkHub onOpenDeck={onOpenDeck} onGoToBuilder={onGoToBuilder} />);

    expect(screen.getByText("Today's Video Deck")).toBeTruthy();
    expect(screen.getByText('Bad Commander Rehab • Ep. 002')).toBeTruthy();
    expect(screen.getAllByText('Akuta, Born of Ash').length).toBeGreaterThanOrEqual(1);
    expect(screen.getByText('EDHREC #23,658')).toBeTruthy();
    expect(screen.getByText('Bracket 2 • No Infinite Combos')).toBeTruthy();
    expect(screen.getAllByText(/\$28\.44 Market \(<\$50 Ultra Budget\)/i).length).toBeGreaterThanOrEqual(1);
    expect(screen.getByText(/Buy on Mana Pool — \$21\.83 on Mana Pool \(before shipping\/tax\)/i)).toBeTruthy();
    expect(screen.getAllByText(/affiliate proceeds go to keeping the app free, at zero extra cost to you/i).length).toBeGreaterThanOrEqual(1);

    // Zero hardcoded "5%" or affiliate percentage claims anywhere in rendered DOM
    expect(container.innerHTML).not.toContain('5%');
    expect(container.innerHTML).not.toMatch(/\b\d+%\s*(affiliate|supports|commission|off|savings?)/i);

    // Mana Pool buy button opens preloaded affiliate checkout URL
    const buyBtn = screen.getByRole('button', { name: /Buy on Mana Pool — \$21\.83/i });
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
    for (const card of ['Megrim', "Raiders' Wake", 'Ivory Tower', 'Empyrial Plate', 'Psychosis Crawler']) {
      expect(fullListEl.textContent).toContain(card);
    }

    fireEvent.click(screen.getByRole('button', { name: /Hide Full 100-Card List/i }));
    expect(document.getElementById('featured-deck-full-list')).toBeNull();

    // Open in builder passes Akuta params with house_rules: ['no_combos']
    const openBtn = screen.getByRole('button', { name: /View & Goldfish 100 Cards on Loreweaver/i });
    fireEvent.click(openBtn);
    expect(onOpenDeck).toHaveBeenCalledWith(
      expect.objectContaining({
        commander: 'Akuta, Born of Ash',
        budget: 'ultra_budget',
        bracket: 2,
        win_con: 'combat',
        house_rules: ['no_combos']
      })
    );

    // Budget (<$100) filter pill keeps Akuta/Mishra/Belbe/Zada and hides Moderate Budget decks
    fireEvent.click(screen.getByRole('button', { name: 'Budget (<$100)' }));
    expect(screen.getByText('4 Decks')).toBeTruthy();
    expect(screen.getAllByText('Akuta, Born of Ash').length).toBeGreaterThanOrEqual(2);
    expect(screen.getAllByText('Mishra, Artificer Prodigy').length).toBeGreaterThanOrEqual(1);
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
