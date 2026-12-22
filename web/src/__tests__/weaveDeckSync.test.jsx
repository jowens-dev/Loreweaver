import React from 'react';
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { render, screen, fireEvent, waitFor, cleanup, within } from '@testing-library/react';
import DeckArchitect from '../DeckArchitect';
import App from '../App';

const OLD_CARD = 'Colossal Dreadmaw';
const NEW_CARD = 'Llanowar Elves';

function makeMockDeck() {
  const categories = {
    commander: [
      {
        name: 'Atraxa, Grand Unifier',
        cmc: 7,
        price: 20.0,
        type_line: 'Legendary Creature — Phyrexian Angel',
        mana_cost: '{3}{G}{W}{U}{B}'
      }
    ],
    win_con: [],
    ramp: [
      {
        name: 'Sol Ring',
        cmc: 1,
        price: 2.0,
        type_line: 'Artifact',
        mana_cost: '{1}'
      }
    ],
    draw: [],
    removal: [],
    synergy: [
      {
        name: OLD_CARD,
        cmc: 6,
        price: 10.0,
        type_line: 'Creature — Dinosaur',
        mana_cost: '{4}{G}{G}'
      }
    ],
    lands: [
      {
        name: 'Forest',
        cmc: 0,
        price: 0.1,
        type_line: 'Basic Land — Forest',
        mana_cost: ''
      }
    ]
  };

  const preSwapText = `// Commander\n1 Atraxa, Grand Unifier\n\n// Ramp (1)\n1 Sol Ring\n\n// Synergy (1)\n1 ${OLD_CARD}\n\n// Lands (1)\n1 Forest`;

  return {
    commander: { name: 'Atraxa, Grand Unifier', color_identity: ['W', 'U', 'B', 'G'] },
    commanders: [{ name: 'Atraxa, Grand Unifier', cmc: 7, type_line: 'Legendary Creature — Phyrexian Angel' }],
    bracket: { tier: 3, name: 'Optimized Casual' },
    budget: 'moderate',
    total_cards: 4,
    categories,
    decklist_text: preSwapText,
    stats: {
      card_count: 4,
      avg_cmc: 9.99,
      total_price: 999.99,
      total_price_usd: 999.99,
      mana_curve: { '0': 0, '1': 1, '2': 0, '3': 0, '4': 0, '5': 0, '6+': 1 },
      roles: { lands: 1, ramp: 1, draw: 0, removal: 0, win_con: 0, synergy: 1 }
    },
    exports: {
      moxfield: `1 Atraxa, Grand Unifier *CMDR*\n1 Sol Ring\n1 ${OLD_CARD}\n1 Forest`,
      archidekt: `1x Atraxa, Grand Unifier *CMDR* [Commander]\n1x Sol Ring [Ramp]\n1x ${OLD_CARD} [Synergy]\n1x Forest [Lands]`,
      mtgo: `// Commander\n1 Atraxa, Grand Unifier\n// Mainboard\n1 Sol Ring\n1 ${OLD_CARD}\n1 Forest`,
      text: preSwapText,
      csv: `Count,Name,Category,CMC,Type\n1,"Atraxa, Grand Unifier",Commander,7,Legendary Creature\n1,Sol Ring,Ramp,1,Artifact\n1,${OLD_CARD},Synergy,6,Creature\n1,Forest,Lands,0,Basic Land`,
      tcgplayer: `1 Atraxa, Grand Unifier\n1 Sol Ring\n1 ${OLD_CARD}\n1 Forest`,
      manapool: `1 Atraxa, Grand Unifier\n1 Sol Ring\n1 ${OLD_CARD}\n1 Forest`
    }
  };
}

function jsonResponse(body, status = 200) {
  return Promise.resolve({
    ok: status >= 200 && status < 300,
    status,
    statusText: status === 200 ? 'OK' : 'Error',
    json: () => Promise.resolve(body)
  });
}

function createFetchMock() {
  return vi.fn((url) => {
    const urlStr = String(url);

    if (urlStr.includes('/api/build')) {
      return jsonResponse(makeMockDeck());
    }
    if (urlStr.includes('/api/swap-candidates')) {
      return jsonResponse([
        {
          name: NEW_CARD,
          cmc: 1,
          price: 0.5,
          type_line: 'Creature — Elf Druid',
          mana_cost: '{G}',
          reason: 'Lower curve ramp synergy'
        }
      ]);
    }
    if (urlStr.includes('/api/analyze')) {
      return jsonResponse({
        resource_profile: { catalyst: 'Ramp', yield: 'Mana', payoff: 'Value' },
        cuts: [
          {
            card: OLD_CARD,
            cmc: 6,
            suggested_replacement: NEW_CARD,
            reason: 'Lower curve'
          }
        ],
        protected_pillars: ['Sol Ring']
      });
    }
    if (urlStr.includes('/api/search')) {
      return jsonResponse([]);
    }
    if (urlStr.includes('api.scryfall.com/cards/named')) {
      return jsonResponse({
        name: 'Atraxa, Grand Unifier',
        type_line: 'Legendary Creature — Phyrexian Angel',
        oracle_text: 'Flying, vigilance, deathtouch, lifelink.',
        color_identity: ['W', 'U', 'B', 'G']
      });
    }
    if (urlStr.includes('api.scryfall.com/cards/collection')) {
      return jsonResponse({
        not_found: [],
        data: [
          {
            name: 'Atraxa, Grand Unifier',
            cmc: 7,
            mana_cost: '{3}{G}{W}{U}{B}',
            type_line: 'Legendary Creature — Phyrexian Angel',
            oracle_text: 'Flying, vigilance, deathtouch, lifelink.',
            colors: ['W', 'U', 'B', 'G'],
            color_identity: ['W', 'U', 'B', 'G'],
            image_uris: { normal: 'https://cards.scryfall.io/normal/atraxa.jpg' }
          },
          {
            name: 'Sol Ring',
            cmc: 1,
            mana_cost: '{1}',
            type_line: 'Artifact',
            oracle_text: '{T}: Add {C}{C}.',
            colors: [],
            color_identity: [],
            image_uris: { normal: 'https://cards.scryfall.io/normal/sol-ring.jpg' }
          },
          {
            name: OLD_CARD,
            cmc: 6,
            mana_cost: '{4}{G}{G}',
            type_line: 'Creature — Dinosaur',
            oracle_text: 'Trample',
            colors: ['G'],
            color_identity: ['G'],
            image_uris: { normal: 'https://cards.scryfall.io/normal/dreadmaw.jpg' }
          },
          {
            name: 'Forest',
            cmc: 0,
            mana_cost: '',
            type_line: 'Basic Land — Forest',
            oracle_text: '({T}: Add {G}.)',
            colors: [],
            color_identity: ['G'],
            image_uris: { normal: 'https://cards.scryfall.io/normal/forest.jpg' }
          }
        ]
      });
    }
    if (urlStr.includes('api.scryfall.com/cards/search')) {
      return jsonResponse({ data: [] });
    }
    return jsonResponse({});
  });
}

describe('Weave Deck cross-tab sync & export regeneration', () => {
  let consoleErrorSpy;

  beforeEach(() => {
    vi.stubGlobal('fetch', createFetchMock());
    consoleErrorSpy = vi.spyOn(console, 'error').mockImplementation(() => {});
  });

  afterEach(() => {
    cleanup();
    vi.unstubAllGlobals();
    consoleErrorSpy.mockRestore();
  });

  it('notifies onDeckChange exactly once per update under StrictMode and regenerates exports on card swap', async () => {
    const onDeckChange = vi.fn();

    render(
      <React.StrictMode>
        <DeckArchitect onDeckChange={onDeckChange} />
      </React.StrictMode>
    );

    const commanderInput = screen.getByPlaceholderText(/Type commander name/i);
    fireEvent.change(commanderInput, { target: { value: 'Atraxa, Grand Unifier' } });

    const weaveBtn = screen.getByRole('button', { name: /Weave 100-Card Deck/i });
    fireEvent.click(weaveBtn);

    await waitFor(() => {
      expect(onDeckChange).toHaveBeenCalledTimes(1);
    });

    const builtDeck = onDeckChange.mock.calls[0][0];
    expect(builtDeck.commander.name).toBe('Atraxa, Grand Unifier');

    const badRenderErrors = consoleErrorSpy.mock.calls.filter((args) =>
      args.some((arg) => typeof arg === 'string' && /Cannot update a component/i.test(arg))
    );
    expect(badRenderErrors).toHaveLength(0);

    // Open swap modal for Colossal Dreadmaw and confirm swap with Llanowar Elves
    const swapBtn = await screen.findByTitle(`Swap ${OLD_CARD} for another Thematic Engine & Synergy`);
    fireEvent.click(swapBtn);

    const swapInBtn = await screen.findByRole('button', { name: /Swap In/i });
    fireEvent.click(swapInBtn);

    await waitFor(() => {
      expect(onDeckChange).toHaveBeenCalledTimes(2);
    });

    const swappedDeck = onDeckChange.mock.calls[1][0];
    for (const fmt of ['moxfield', 'archidekt', 'mtgo', 'text', 'csv', 'tcgplayer', 'manapool']) {
      expect(swappedDeck.exports[fmt]).toContain(NEW_CARD);
      expect(swappedDeck.exports[fmt]).not.toContain(OLD_CARD);
    }
    expect(swappedDeck.decklist_text).toContain(NEW_CARD);
    expect(swappedDeck.decklist_text).not.toContain(OLD_CARD);
    expect(swappedDeck.stats.avg_cmc).toBe(1);
    expect(swappedDeck.stats.total_price).toBe(22.6);
    expect(swappedDeck.stats.total_price_usd).toBe(22.6);

    const postSwapErrors = consoleErrorSpy.mock.calls.filter((args) =>
      args.some((arg) => typeof arg === 'string' && /Cannot update a component/i.test(arg))
    );
    expect(postSwapErrors).toHaveLength(0);
  });

  it('regenerates all export formats and recomputes stats without leaking cut card metadata when App.handleSwapCard applies a Cohesion Tactical Cut', async () => {
    render(
      <React.StrictMode>
        <App />
      </React.StrictMode>
    );

    const commanderInput = screen.getByPlaceholderText(/Type commander name/i);
    fireEvent.change(commanderInput, { target: { value: 'Atraxa, Grand Unifier' } });

    const weaveBtn = screen.getByRole('button', { name: /Weave 100-Card Deck/i });
    fireEvent.click(weaveBtn);

    // Wait for background analysis header pill, then switch to Cohesion tab
    const activePill = await screen.findByTitle(/Click to view Cohesion analysis/i);
    fireEvent.click(activePill);

    // Wait for background /api/analyze to populate the Tactical Cut swap button
    const tacticalSwapBtn = await screen.findByRole('button', { name: new RegExp(`Swap for ${NEW_CARD}`, 'i') });
    fireEvent.click(tacticalSwapBtn);

    // Return to Weave Deck to check recomputed stats and export modal
    const returnToWeaveBtn = screen.getByRole('button', { name: /Open in Weave Deck/i });
    fireEvent.click(returnToWeaveBtn);

    // Verify recomputed stats do NOT leak Colossal Dreadmaw's $10.00 price or 6 CMC:
    // total_price = 20.00 (Atraxa) + 2.00 (Sol Ring) + 0.25 (unknown price fallback) + 0.10 (Forest) = $22.35
    // avg_cmc = 1 (mean over known-CMC nonland [Sol Ring (1)])
    await waitFor(() => {
      expect(screen.getByText('$22.35')).toBeTruthy();
      expect(within(screen.getByText('Average Nonland CMC:').parentElement).getByText('1')).toBeTruthy();
    });

    // Open Export Modal and verify every export tab reflects the swapped card
    const exportBtn = screen.getByRole('button', { name: /Export Options/i });
    fireEvent.click(exportBtn);

    const modalHeader = screen.getByText('Export 100-Card Deck');
    const modal = modalHeader.closest('div').parentElement.parentElement.parentElement;

    const formatLabels = [
      /^Mana Pool\s*Affiliate Link$/i,
      /^Moxfield\s*Popular$/i,
      /^TCGplayer\s*Affiliate Commerce$/i,
      /^Archidekt\s*Categorized$/i,
      /^MTGO \(\.dec\)\s*Native$/i,
      /^Plain Text \(\.txt\)\s*Clean$/i,
      /^CSV Spreadsheet\s*Data$/i
    ];

    for (const pattern of formatLabels) {
      const tabBtn = within(modal).getByRole('button', { name: pattern });
      fireEvent.click(tabBtn);

      const textarea = within(modal).getByRole('textbox');
      expect(textarea.value).toContain(NEW_CARD);
      expect(textarea.value).not.toContain(OLD_CARD);
      if (pattern.source.startsWith('^CSV')) {
        expect(textarea.value).not.toContain('Creature — Dinosaur');
        expect(textarea.value).not.toContain(`,${NEW_CARD},Synergy,6,`);
      }
    }

    const badRenderErrors = consoleErrorSpy.mock.calls.filter((args) =>
      args.some((arg) => typeof arg === 'string' && /Cannot update a component/i.test(arg))
    );
    expect(badRenderErrors).toHaveLength(0);
  });

  it('prevents split-brain on multi-copy basic lands, ignores commander/missing cuts, and avoids $ regex corruption', async () => {
    const basicDeck = makeMockDeck();
    basicDeck.categories.lands = [
      { name: 'Forest', cmc: 0, price: 0.1, type_line: 'Basic Land — Forest', mana_cost: '' },
      { name: 'Forest', cmc: 0, price: 0.1, type_line: 'Basic Land — Forest', mana_cost: '' }
    ];
    const weirdReplacement = 'Reliquary $& $1 $$ Tower';

    vi.stubGlobal('fetch', vi.fn((url) => {
      const urlStr = String(url);
      if (urlStr.includes('/api/build')) return jsonResponse(basicDeck);
      if (urlStr.includes('/api/analyze')) {
        return jsonResponse({
          resource_profile: { catalyst: 'Ramp', yield: 'Mana', payoff: 'Value' },
          cuts: [
            { card: 'Atraxa, Grand Unifier', cmc: 7, suggested_replacement: 'Illegal Swap', reason: 'Commander guard' },
            { card: 'Ghost Card Not In Deck', cmc: 4, suggested_replacement: 'Other Card', reason: 'Missing guard' },
            { card: 'Forest', cmc: 0, suggested_replacement: weirdReplacement, reason: 'Basic land upgrade' }
          ],
          protected_pillars: []
        });
      }
      if (urlStr.includes('/api/search')) return jsonResponse([]);
      if (urlStr.includes('api.scryfall.com/cards/named')) {
        return jsonResponse({
          name: 'Atraxa, Grand Unifier',
          type_line: 'Legendary Creature — Phyrexian Angel',
          oracle_text: 'Flying.',
          color_identity: ['W', 'U', 'B', 'G']
        });
      }
      if (urlStr.includes('api.scryfall.com/cards/collection')) return jsonResponse({ not_found: [], data: [] });
      return jsonResponse({});
    }));

    render(<App />);

    fireEvent.change(screen.getByPlaceholderText(/Type commander name/i), { target: { value: 'Atraxa, Grand Unifier' } });
    fireEvent.click(screen.getByRole('button', { name: /Weave 100-Card Deck/i }));

    const activePill = await screen.findByTitle(/Click to view Cohesion analysis/i);
    fireEvent.click(activePill);

    // Commander and missing card cuts must NOT mutate decklist or remove the cut entry
    const cmdSwapBtn = await screen.findByRole('button', { name: /Swap for Illegal Swap/i });
    fireEvent.click(cmdSwapBtn);
    expect(screen.getByRole('button', { name: /Swap for Illegal Swap/i })).toBeTruthy();

    const missingSwapBtn = screen.getByRole('button', { name: /Swap for Other Card/i });
    fireEvent.click(missingSwapBtn);
    expect(screen.getByRole('button', { name: /Swap for Other Card/i })).toBeTruthy();

    // Multi-copy basic land swap must replace exactly 1 Forest in BOTH Audit decklist and Weave Deck exports
    const landSwapBtn = screen.getByRole('button', { name: /Swap for Reliquary/i });
    fireEvent.click(landSwapBtn);

    const returnToWeaveBtn = screen.getByRole('button', { name: /Open in Weave Deck/i });
    fireEvent.click(returnToWeaveBtn);

    fireEvent.click(screen.getByRole('button', { name: /Export Options/i }));
    const modal = screen.getByText('Export 100-Card Deck').closest('div').parentElement.parentElement.parentElement;
    fireEvent.click(within(modal).getByRole('button', { name: /^Plain Text \(\.txt\)\s*Clean$/i }));
    const exportText = within(modal).getByRole('textbox').value;

    expect(exportText).toContain('1 Forest');
    expect(exportText).toContain(`1 ${weirdReplacement}`);
    expect(exportText).not.toContain('2 Forest');
    expect(exportText).not.toContain(`2 ${weirdReplacement}`);
    expect(exportText).toContain('1 Atraxa, Grand Unifier');
    expect(exportText).not.toContain('Illegal Swap');

    // Audit tab decklist must match Weave Deck (1 Forest + 1 replacement, NOT 2 replacements)
    fireEvent.click(within(modal).getByTitle('Close (Esc)'));
    fireEvent.click(screen.getByRole('button', { name: /Audit/i }));
    const auditTextarea = screen.getAllByRole('textbox').find(
      (el) => el.tagName === 'TEXTAREA' && el.value.includes('Atraxa, Grand Unifier')
    );
    expect(auditTextarea.value).toContain('1 Forest');
    expect(auditTextarea.value).toContain(`1 ${weirdReplacement}`);
    expect(auditTextarea.value).not.toContain(`2 ${weirdReplacement}`);
  });
});
