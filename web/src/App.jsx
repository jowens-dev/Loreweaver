import React, { useEffect, useState, useCallback, useRef } from 'react';
import { fetchCardsMetadata } from './utils/scryfall';
import { parseDecklistText, calculateCohesionScore, calculateFlavorProfile, analyzeIntentionalExperience } from './utils/themeEngine';
import { analyzeStress } from './utils/stressTester';
import { detectBrokenChains, fetchSpiceRecommendations } from './utils/spiceInjector';
import DeckArchitect from './DeckArchitect';
import CreatorLinkHub from './components/CreatorLinkHub';
import CommanderAutocomplete from './components/CommanderAutocomplete';
import CardTooltip from './components/CardTooltip';
import SupportModal from './components/SupportModal';
import {
  exportToMoxfield,
  exportToArchidekt,
  exportToMtgo,
  exportToText,
  exportToCsv,
  exportToTcgplayer,
  exportToManaPool
} from './utils/deckExport';
const getApiBaseUrl = () => {
  if (import.meta.env.VITE_API_URL) return import.meta.env.VITE_API_URL;
  if (typeof window !== 'undefined' && window.location.hostname === 'localhost') {
    return 'http://localhost:8000';
  }
  return 'https://api.lore-weaver.app';
};
const RECOMMENDATION_API_URL = `${getApiBaseUrl()}/api/recommendations`;
const CARD_BACK_FALLBACK = 'https://cards.scryfall.io/back.jpg';
const RECOMMENDATION_LANE_ORDER = ['lands', 'ramp', 'draw', 'removal', 'synergy', 'utility', 'other'];

const LANE_LABELS = {
  lands: 'Lands',
  ramp: 'Ramp',
  draw: 'Draw',
  removal: 'Removal',
  synergy: 'Synergy',
  utility: 'Utility',
  other: 'Other'
};

const normalizeLaneKey = (value) => {
  const normalized = String(value || 'other').toLowerCase();

  if (normalized.includes('land')) return 'lands';
  if (normalized.includes('ramp') || normalized.includes('mana')) return 'ramp';
  if (normalized.includes('draw') || normalized.includes('card advantage')) return 'draw';
  if (normalized.includes('removal') || normalized.includes('interaction') || normalized.includes('answer')) return 'removal';
  if (normalized.includes('utility') || normalized.includes('toolbox')) return 'utility';
  if (normalized.includes('synergy') || normalized.includes('engine') || normalized.includes('core')) return 'synergy';
  return normalized;
};

const normalizeRecommendationCard = (card) => ({
  name: card?.name || 'Unnamed Card',
  mana_cost: card?.mana_cost || '',
  type_line: card?.type_line || card?.type || '',
  oracle_text: card?.oracle_text || '',
  image_url: card?.image_url || card?.imageUrl || card?.image || '',
  edhrec_rank: card?.edhrec_rank ?? card?.rank ?? null
});

const laneTitle = (key) => LANE_LABELS[key] || String(key || 'Other').replace(/[_-]+/g, ' ').replace(/\b\w/g, (char) => char.toUpperCase());

const mapRecommendationResponse = (payload) => {
  const lanes = new Map();

  const addCard = (laneName, card) => {
    const laneKey = normalizeLaneKey(laneName);
    const nextCard = normalizeRecommendationCard(card);
    if (!lanes.has(laneKey)) {
      lanes.set(laneKey, []);
    }
    lanes.get(laneKey).push(nextCard);
  };

  const addLaneObject = (laneName, cards) => {
    if (!Array.isArray(cards)) return;
    cards.forEach((card) => addCard(laneName, card));
  };

  if (Array.isArray(payload)) {
    payload.forEach((entry) => {
      if (!entry) return;

      if (Array.isArray(entry.cards)) {
        addLaneObject(entry.title || entry.name || entry.category || entry.lane || entry.section || 'other', entry.cards);
        return;
      }

      addCard(entry.lane || entry.category || entry.section || entry.bucket || entry.kind || entry.group || 'other', entry);
    });
  } else if (payload && typeof payload === 'object') {
    const lanePayload = payload.data || payload.swimlanes || payload.recommendations || payload.categories || payload.lanes || payload.sections || payload.groups;

    if (lanePayload && typeof lanePayload === 'object' && !Array.isArray(lanePayload)) {
      Object.entries(lanePayload).forEach(([laneName, cards]) => addLaneObject(laneName, cards));
    } else if (Array.isArray(lanePayload)) {
      lanePayload.forEach((entry) => {
        if (!entry) return;

        if (Array.isArray(entry.cards)) {
          addLaneObject(entry.title || entry.name || entry.category || entry.lane || entry.section || 'other', entry.cards);
          return;
        }

        addCard(entry.lane || entry.category || entry.section || entry.bucket || entry.kind || entry.group || 'other', entry);
      });
    } else {
      ['lands', 'ramp', 'draw', 'removal', 'synergy', 'utility', 'other'].forEach((laneName) => {
        if (Array.isArray(payload[laneName])) {
          addLaneObject(laneName, payload[laneName]);
        }
      });
    }
  }

  return RECOMMENDATION_LANE_ORDER
    .filter((laneKey) => lanes.has(laneKey))
    .map((laneKey) => ({ title: laneTitle(laneKey), cards: lanes.get(laneKey) }))
    .concat(
      [...lanes.entries()]
        .filter(([laneKey]) => !RECOMMENDATION_LANE_ORDER.includes(laneKey))
        .map(([laneKey, cards]) => ({ title: laneTitle(laneKey), cards }))
    );
};

const getInitialTab = () => {
  if (typeof window === 'undefined') return 'builder';
  const path = window.location.pathname.toLowerCase();
  if (path === '/links' || path === '/link' || path === '/bio' || path === '/decks' || path.startsWith('/links') || path.startsWith('/link')) return 'links';
  const params = new URLSearchParams(window.location.search);
  if (params.get('tab') === 'links') return 'links';
  return 'builder';
};

function App() {
  const [activeTab, setActiveTab] = useState(getInitialTab);
  const [architectParams, setArchitectParams] = useState(null);
  const [isSupportModalOpen, setIsSupportModalOpen] = useState(false);
  const [activeWovenDeck, setActiveWovenDeck] = useState(null);
  const [commander, setCommander] = useState('Kozilek, the Great Distortion');
  const [bracket, setBracket] = useState(2);
  const [targetIX, setTargetIX] = useState('Aggro-Combat');
  const [decklist, setDecklist] = useState(
    `// Commander\n` +
    `1 Kozilek, the Great Distortion\n\n` +
    `// Lands\n` +
    `37 Wastes\n\n` +
    `// Spells\n` +
    `1 Sol Ring\n` +
    `1 Thran Dynamo\n` +
    `1 Mind Stone\n` +
    `1 Worn Powerstone\n` +
    `1 Everflowing Chalice\n` +
    `1 Hedron Archive\n` +
    `1 Kozilek's Channeler\n` +
    `1 Palladium Myr\n` +
    `1 Gilded Lotus\n` +
    `1 Kozilek's Command\n` +
    `1 Endbringer\n` +
    `1 Solemn Simulacrum\n` +
    `1 All Is Dust\n` +
    `1 Titan's Presence\n` +
    `1 Not of This World\n` +
    `1 Introduction to Prophecy\n` +
    `1 Warping Wail\n` +
    `1 Spatial Contortion\n` +
    `1 Swiftfoot Boots\n` +
    `1 Lightning Greaves\n` +
    `1 Soul of New Phyrexia`
  );
  
  const [hasInteracted, setHasInteracted] = useState(false);
  const [loading, setLoading] = useState(false);
  const [analyzed, setAnalyzed] = useState(false);
  const [results, setResults] = useState(null);
  const [backendAnalysis, setBackendAnalysis] = useState(null);
  const latestAnalysisIdRef = useRef(0);

  const [brokenChains, setBrokenChains] = useState([]);
  const [spiceRecommendations, setSpiceRecommendations] = useState([]);
  const [spiceLoading, setSpiceLoading] = useState(false);
  const [selectedChainIndex, setSelectedChainIndex] = useState(0);
  const [commanderQuery, setCommanderQuery] = useState(commander);
  const [requestedCommander, setRequestedCommander] = useState('');
  const [spiceLevel, setSpiceLevel] = useState(50);
  const [recommendationLanes, setRecommendationLanes] = useState([]);
  const [recommendationLoading, setRecommendationLoading] = useState(false);
  const [recommendationError, setRecommendationError] = useState('');
  const [hasRequestedRecommendations, setHasRequestedRecommendations] = useState(false);

  const runDeckAnalysis = useCallback(async (
    targetDecklist = decklist,
    targetCommander = commander,
    targetBracket = bracket,
    switchTabToCohesion = false
  ) => {
    const listText = (targetDecklist || '').trim();
    if (!listText) return;

    const currentAnalysisId = ++latestAnalysisIdRef.current;
    setLoading(true);

    try {
      // 1. Call Backend Hybrid Analysis Engine
      try {
        const analyzeRes = await fetch(`${getApiBaseUrl()}/api/analyze`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            commander: (targetCommander || '').trim(),
            decklist: listText,
            spice: spiceLevel
          })
        });
        if (analyzeRes.ok && latestAnalysisIdRef.current === currentAnalysisId) {
          const analyzeData = await analyzeRes.json();
          setBackendAnalysis(analyzeData);
        }
      } catch (err) {
        console.warn("Backend /api/analyze unavailable:", err);
      }

      // 2. Fetch Commander details dynamically from Scryfall
      let commanderCardInfo = null;
      try {
        let cleanCommander = (targetCommander || '').trim();
        const commMatch = cleanCommander.match(/^(\d+)\s+(.+)$/);
        if (commMatch) {
          cleanCommander = commMatch[2].trim();
        }
        if (cleanCommander) {
          const res = await fetch(`https://api.scryfall.com/cards/named?exact=${encodeURIComponent(cleanCommander)}`, {
            headers: {
              "Accept": "application/json;q=0.9,*/*;q=0.8"
            }
          });
          if (res.ok) {
            const data = await res.json();
            const faces = Array.isArray(data.card_faces) ? data.card_faces : [];

            let typeLine = data.type_line || "";
            if (!typeLine && faces.length > 0) {
              typeLine = faces.map(f => f.type_line || "").filter(Boolean).join(" // ");
            }

            let types = [];
            let subtypes = [];
            if (typeLine) {
              const faceTypeLines = typeLine.split("//");
              for (const ftl of faceTypeLines) {
                const parts = ftl.split("—");
                types.push(...parts[0].trim().split(/\s+/).map(t => t.toLowerCase()));
                if (parts[1]) {
                  subtypes.push(...parts[1].trim().split(/\s+/).filter(Boolean).map(s => s.toLowerCase()));
                }
              }
              types = [...new Set(types)];
              subtypes = [...new Set(subtypes)];
            }

            let oracleText = data.oracle_text || "";
            if (!oracleText && faces.length > 0) {
              oracleText = faces.map(f => f.oracle_text || "").filter(Boolean).join("\n//\n");
            }

            commanderCardInfo = {
              name: data.name,
              raw_type: typeLine,
              types,
              subtypes,
              oracle_text: oracleText,
              colors: data.color_identity || []
            };
          }
        }
      } catch (e) {
        console.error("Could not fetch commander info from Scryfall:", e);
      }

      // 3. Parse deck lists
      const parsedNames = parseDecklistText(listText);
      
      // 4. Batch fetch card details from Scryfall API
      const db = await fetchCardsMetadata(parsedNames);
      
      // 5. Run theme calculations
      const cohesion = calculateCohesionScore(parsedNames, db);
      const flavor = calculateFlavorProfile(parsedNames, db);
      const ix = analyzeIntentionalExperience(parsedNames, db, targetIX, targetBracket);
      
      // 6. Run stress-tester engine calculations
      const stress = analyzeStress(parsedNames, db, commanderCardInfo, cohesion);
      
      // 7. Broken chain detection
      const chains = detectBrokenChains(parsedNames, db);

      if (latestAnalysisIdRef.current === currentAnalysisId) {
        setBrokenChains(chains);
        setSelectedChainIndex(0);
        setSpiceRecommendations([]);
        
        setResults({
          cohesion,
          flavor,
          ix,
          stress,
          totalCards: parsedNames.length,
          commanderInfo: commanderCardInfo
        });
        setAnalyzed(true);

        // Trigger spice fetch for first broken chain
        if (chains.length > 0) {
          setSpiceLoading(true);
          const firstChain = chains[0];
          const colorIdentity = commanderCardInfo ? commanderCardInfo.colors : [];
          const recs = await fetchSpiceRecommendations(firstChain.queryKeyword, colorIdentity);
          if (latestAnalysisIdRef.current === currentAnalysisId) {
            setSpiceRecommendations(recs);
            setSpiceLoading(false);
          }
        }

        if (switchTabToCohesion) {
          setActiveTab('cohesion');
        }
      }
    } catch (error) {
      if (switchTabToCohesion) {
        alert(`Error analyzing deck list: ${error.message || error}`);
      }
      console.error("Deck analysis error:", error);
    } finally {
      if (latestAnalysisIdRef.current === currentAnalysisId) {
        setLoading(false);
      }
    }
  }, [decklist, commander, bracket, targetIX, spiceLevel]);

  const handleAnalyze = () => {
    runDeckAnalysis(decklist, commander, bracket, true);
  };

  const handleWovenDeckChange = useCallback((wovenDeck) => {
    if (!wovenDeck) return;
    setActiveWovenDeck(wovenDeck);

    const cmdName = wovenDeck.commander?.name || (typeof wovenDeck.commander === 'string' ? wovenDeck.commander : '') || '';
    const text = wovenDeck.decklist_text || '';
    const tier = wovenDeck.bracket?.tier || (typeof wovenDeck.bracket === 'number' ? wovenDeck.bracket : 3);

    if (cmdName) {
      setCommander(cmdName);
      setCommanderQuery(cmdName);
    }
    if (text) {
      setDecklist(text);
    }
    if (tier) {
      setBracket(tier);
    }
    setHasInteracted(true);

    // Auto-analyze in background so Cohesion, Stress, and Spice tabs are instantly populated!
    if (text && cmdName) {
      runDeckAnalysis(text, cmdName, tier, false);
    }
  }, [runDeckAnalysis]);

  const handleLoadArchitectDeck = (cmdName, text, targetTier = bracket) => {
    if (cmdName) {
      setCommander(cmdName);
      setCommanderQuery(cmdName);
    }
    if (text) setDecklist(text);
    if (targetTier) setBracket(targetTier);

    if (analyzed && results) {
      setActiveTab('cohesion');
    } else {
      runDeckAnalysis(text || decklist, cmdName || commander, targetTier, true);
    }
  };

  const handleSwapCard = (cutCard, replacementCard) => {
    const replacementName = typeof replacementCard === 'string' ? replacementCard : replacementCard?.name;
    if (!cutCard || !replacementName) return;

    const cutLower = cutCard.toLowerCase();
    const escaped = cutCard.replace(/[-/\\^$*+?.()|[\]{}]/g, '\\$&');
    const regex = new RegExp(`(^|\\n)(\\d+x?\\s+)?${escaped}(\\r?$)`, 'mi');
    const nextDecklist = decklist.replace(regex, (_m, p1, p2 = '') => `${p1}${p2}${replacementName}`);

    if (activeWovenDeck) {
      const commanderNames = new Set();
      if (activeWovenDeck.commander?.name) {
        commanderNames.add(activeWovenDeck.commander.name.toLowerCase());
      } else if (typeof activeWovenDeck.commander === 'string') {
        commanderNames.add(activeWovenDeck.commander.toLowerCase());
      }
      if (Array.isArray(activeWovenDeck.commanders)) {
        for (const cmd of activeWovenDeck.commanders) {
          if (cmd?.name) commanderNames.add(cmd.name.toLowerCase());
        }
      }
      if (Array.isArray(activeWovenDeck.categories?.commander)) {
        for (const cmd of activeWovenDeck.categories.commander) {
          if (cmd?.name) commanderNames.add(cmd.name.toLowerCase());
        }
      }
      if (commanderNames.has(cutLower)) {
        return;
      }

      const updatedCategories = { ...(activeWovenDeck.categories || {}) };
      const isObjReplacement = typeof replacementCard === 'object' && replacementCard !== null;
      let replaced = false;

      for (const [catKey, cards] of Object.entries(updatedCategories)) {
        if (catKey === 'commander' || !Array.isArray(cards)) continue;
        const idx = cards.findIndex(c => c?.name?.toLowerCase() === cutLower);
        if (idx !== -1) {
          const updatedList = [...cards];
          updatedList[idx] = isObjReplacement
            ? {
                name: replacementName,
                cmc: typeof replacementCard.cmc === 'number' && Number.isFinite(replacementCard.cmc) ? replacementCard.cmc : null,
                price: typeof replacementCard.price === 'number' && Number.isFinite(replacementCard.price) ? replacementCard.price : null,
                type_line: replacementCard.type_line || '',
                mana_cost: replacementCard.mana_cost || '',
                oracle_text: replacementCard.oracle_text || '',
                colors: Array.isArray(replacementCard.colors) ? replacementCard.colors : [],
                color_identity: Array.isArray(replacementCard.color_identity) ? replacementCard.color_identity : [],
                image_url: replacementCard.image_url ?? null,
                mana_pool_url: replacementCard.mana_pool_url ?? null
              }
            : {
                name: replacementName,
                cmc: null,
                price: null,
                type_line: '',
                mana_cost: '',
                oracle_text: '',
                colors: [],
                color_identity: [],
                image_url: null,
                mana_pool_url: null
              };
          updatedCategories[catKey] = updatedList;
          replaced = true;
          break;
        }
      }

      if (!replaced) {
        return;
      }

      const nonlandCards = [];
      let totalDeckPrice = 0;
      for (const [catName, cards] of Object.entries(updatedCategories)) {
        if (!Array.isArray(cards)) continue;
        for (const c of cards) {
          const cPrice = typeof c?.price === 'number' && c.price < 990 ? c.price : 0.25;
          totalDeckPrice += cPrice;
          if (catName === 'commander' || catName === 'lands') continue;
          const typeLine = (c?.type_line || '').toLowerCase();
          if (!typeLine.includes('land')) {
            nonlandCards.push(c);
          }
        }
      }
      totalDeckPrice = Number(totalDeckPrice.toFixed(2));

      const nonlandWithCmc = nonlandCards.filter((c) => typeof c?.cmc === 'number' && Number.isFinite(c.cmc));
      const avgCmc = nonlandWithCmc.length > 0
        ? Number((nonlandWithCmc.reduce((sum, c) => sum + c.cmc, 0) / nonlandWithCmc.length).toFixed(2))
        : 0;

      const manaCurve = { "0": 0, "1": 0, "2": 0, "3": 0, "4": 0, "5": 0, "6+": 0 };
      for (const c of nonlandWithCmc) {
        const cmcVal = Math.floor(c.cmc);
        if (cmcVal >= 6) manaCurve["6+"] += 1;
        else if (cmcVal >= 0) manaCurve[String(cmcVal)] += 1;
      }

      const updatedStats = {
        ...activeWovenDeck.stats,
        avg_cmc: avgCmc,
        total_price: totalDeckPrice,
        total_price_usd: totalDeckPrice,
        mana_curve: manaCurve,
        roles: {
          ...activeWovenDeck.stats?.roles,
          lands: (updatedCategories.lands || []).length,
          ramp: (updatedCategories.ramp || []).length,
          draw: (updatedCategories.draw || []).length,
          removal: (updatedCategories.removal || []).length,
          win_con: (updatedCategories.win_con || []).length,
          synergy: (updatedCategories.synergy || []).length
        }
      };

      const deckForExport = {
        ...activeWovenDeck,
        categories: updatedCategories,
        stats: updatedStats,
        decklist_text: ''
      };

      const updatedExports = {
        moxfield: exportToMoxfield(deckForExport),
        archidekt: exportToArchidekt(deckForExport),
        mtgo: exportToMtgo(deckForExport),
        text: exportToText(deckForExport),
        csv: exportToCsv(deckForExport),
        tcgplayer: exportToTcgplayer(deckForExport),
        manapool: exportToManaPool(deckForExport)
      };

      const syncedDecklistText = updatedExports.text || nextDecklist;
      setDecklist(syncedDecklistText);

      if (backendAnalysis?.cuts) {
        setBackendAnalysis({
          ...backendAnalysis,
          cuts: backendAnalysis.cuts.filter((c) => c.card !== cutCard),
          protected_pillars: [...(backendAnalysis.protected_pillars || []), replacementName]
        });
      }

      setActiveWovenDeck({
        ...activeWovenDeck,
        categories: updatedCategories,
        stats: updatedStats,
        exports: updatedExports,
        decklist_text: syncedDecklistText
      });
      return;
    }

    setDecklist(nextDecklist);
    if (backendAnalysis?.cuts) {
      setBackendAnalysis({
        ...backendAnalysis,
        cuts: backendAnalysis.cuts.filter((c) => c.card !== cutCard),
        protected_pillars: [...(backendAnalysis.protected_pillars || []), replacementName]
      });
    }
  };

  const handleSelectChain = async (index) => {
    setSelectedChainIndex(index);
    setSpiceLoading(true);
    setSpiceRecommendations([]);
    const chain = brokenChains[index];
    const colorIdentity = results?.commanderInfo ? results.commanderInfo.colors : [];
    const recs = await fetchSpiceRecommendations(chain.queryKeyword, colorIdentity);
    setSpiceRecommendations(recs);
    setSpiceLoading(false);
  };

  const handleCommanderSearch = () => {
    const nextCommander = commanderQuery.trim();

    if (!nextCommander) return;

    setRequestedCommander(nextCommander);
    setHasRequestedRecommendations(true);
  };

  useEffect(() => {
    if (!hasRequestedRecommendations || !requestedCommander.trim()) {
      return;
    }

    const controller = new AbortController();

    const loadRecommendations = async () => {
      setRecommendationLoading(true);
      setRecommendationError('');

      try {
        const url = new URL(RECOMMENDATION_API_URL);
        url.searchParams.set('commander', requestedCommander.trim());
        url.searchParams.set('spice', String(spiceLevel));

        const response = await fetch(url.toString(), { signal: controller.signal });

        if (!response.ok) {
          throw new Error(`Request failed with status ${response.status}`);
        }

        const payload = await response.json();
        setRecommendationLanes(mapRecommendationResponse(payload));
      } catch (error) {
        if (error?.name !== 'AbortError') {
          setRecommendationLanes([]);
          setRecommendationError(error?.message || 'Could not load recommendations from the backend.');
        }
      } finally {
        if (!controller.signal.aborted) {
          setRecommendationLoading(false);
        }
      }
    };

    loadRecommendations();

    return () => controller.abort();
  }, [hasRequestedRecommendations, requestedCommander, spiceLevel]);

  const getCohesionStyleClass = (score) => {
    if (score >= 75) return 'cohesion-excellent';
    if (score >= 50) return 'cohesion-moderate';
    return 'cohesion-low';
  };

  const getCohesionText = (score) => {
    if (score >= 75) return 'Excellent';
    if (score >= 50) return 'Moderate';
    return 'Low Cohesion';
  };

  return (
    <div className="app-container">
      {/* Header */}
      <header className="app-header" style={{ 
        display: 'flex', 
        alignItems: 'center', 
        justifyContent: 'space-between', 
        padding: '12px 16px',
        flexWrap: 'wrap',
        gap: '8px'
      }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: '10px', minWidth: 0, flexWrap: 'wrap' }}>
          <img src="/logo.png" alt="Loreweaver Logo" className="logo-img" />
          <h1 className="app-title" style={{ margin: 0, fontSize: '1.25rem' }}>Loreweaver</h1>
          {commander && (activeWovenDeck || analyzed) && (
            <div 
              onClick={() => setActiveTab('cohesion')}
              style={{
                display: 'inline-flex',
                alignItems: 'center',
                gap: '6px',
                padding: '4px 10px',
                borderRadius: '16px',
                background: 'rgba(147, 51, 234, 0.22)',
                border: '1px solid rgba(192, 132, 252, 0.4)',
                fontSize: '0.78rem',
                color: 'var(--text-white)',
                cursor: 'pointer',
                transition: 'all 0.15s ease'
              }}
              title="Click to view Cohesion analysis for this active deck"
            >
              <span style={{ color: '#c084fc' }}>✨</span>
              <span style={{ maxWidth: '160px', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap', fontWeight: '600' }}>
                {commander}
              </span>
              <span style={{ opacity: 0.5 }}>•</span>
              <span style={{ fontSize: '0.72rem', color: loading ? '#facc15' : '#38bdf8' }}>
                {loading ? 'Analyzing...' : analyzed ? '✓ Synced' : `Tier ${bracket}`}
              </span>
            </div>
          )}
        </div>
        <div style={{ display: 'flex', alignItems: 'center', gap: '8px', flexWrap: 'wrap' }}>
          <button
            onClick={() => setActiveTab('links')}
            className="btn"
            style={{
              display: 'inline-flex',
              alignItems: 'center',
              gap: '6px',
              padding: '7px 14px',
              borderRadius: '20px',
              fontSize: '0.84rem',
              fontWeight: '600',
              cursor: 'pointer',
              background: activeTab === 'links'
                ? 'linear-gradient(135deg, rgba(147, 51, 234, 0.45), rgba(56, 189, 248, 0.35))'
                : 'rgba(28, 15, 53, 0.85)',
              border: activeTab === 'links' ? '1px solid #c084fc' : '1px solid rgba(59, 38, 104, 0.8)',
              color: activeTab === 'links' ? '#ffffff' : 'var(--text-accent)',
              transition: 'all 0.15s ease',
              boxShadow: activeTab === 'links' ? '0 0 12px rgba(192, 132, 252, 0.35)' : 'none'
            }}
            title="Video Decks & Link Hub"
          >
            <span>🎬</span>
            <span>Video Decks</span>
          </button>

          <button
            onClick={() => setIsSupportModalOpen(true)}
            className="btn"
            style={{
              display: 'inline-flex',
              alignItems: 'center',
              gap: '6px',
              padding: '7px 14px',
              borderRadius: '20px',
              fontSize: '0.84rem',
              fontWeight: '600',
              cursor: 'pointer',
              background: 'linear-gradient(135deg, rgba(245, 158, 11, 0.2), rgba(234, 179, 8, 0.3))',
              border: '1px solid #f59e0b',
              color: '#fef08a',
              transition: 'all 0.15s ease',
              boxShadow: '0 0 12px rgba(245, 158, 11, 0.25)'
            }}
            title="Support Loreweaver development"
          >
            <span>☕</span>
            <span>Support</span>
          </button>
        </div>
      </header>

      {/* Main Tab Switcher */}
      <main className="tab-content">
        <div className="tab-panel" style={{ display: activeTab === 'input' ? 'block' : 'none' }}>
          <h2>Deck Analysis Input</h2>

          {activeWovenDeck && (
            <div style={{
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'space-between',
              flexWrap: 'wrap',
              gap: '8px',
              padding: '10px 14px',
              marginBottom: '16px',
              borderRadius: '8px',
              background: 'rgba(147, 51, 234, 0.15)',
              border: '1px solid rgba(192, 132, 252, 0.35)'
            }}>
              <div style={{ display: 'flex', alignItems: 'center', gap: '8px', fontSize: '0.85rem' }}>
                <span>✨</span>
                <span>Deck translated from <strong>Weave Deck</strong>: <strong style={{ color: '#c084fc' }}>{commander}</strong> ({results?.totalCards || 100} cards)</span>
              </div>
              <div style={{ display: 'flex', gap: '6px' }}>
                <button
                  type="button"
                  onClick={() => setActiveTab('builder')}
                  className="btn"
                  style={{ fontSize: '0.74rem', padding: '4px 10px', background: 'rgba(147, 51, 234, 0.25)', border: '1px solid #c084fc', color: '#f3e8ff', borderRadius: '6px', cursor: 'pointer' }}
                >
                  Return to Weave Deck ✨
                </button>
                {analyzed && (
                  <button
                    type="button"
                    onClick={() => setActiveTab('cohesion')}
                    className="btn"
                    style={{ fontSize: '0.74rem', padding: '4px 10px', background: 'rgba(56, 189, 248, 0.2)', border: '1px solid #38bdf8', color: '#38bdf8', borderRadius: '6px', cursor: 'pointer' }}
                  >
                    View Cohesion Dashboard 🔮
                  </button>
                )}
              </div>
            </div>
          )}
            
            <div className="card">
              <div className="form-group">
                <label className="form-label">Commander Name</label>
                <CommanderAutocomplete
                  value={commander}
                  onChange={setCommander}
                  className="text-input"
                  placeholder="e.g. Atraxa, Praetors' Voice"
                />
              </div>

              <div className="form-group">
                <label className="form-label">Target Intentional Experience (IX)</label>
                <select 
                  className="text-input"
                  value={targetIX}
                  onChange={(e) => setTargetIX(e.target.value)}
                >
                  <option value="Aggro-Combat">Aggro-Combat (Combat focused, damage modifiers)</option>
                  <option value="Grindy Value Engine">Grindy Value Engine (Graveyard, draw, end-step triggers)</option>
                  <option value="Deterministic Combo">Deterministic Combo (Infinite loops, tutors, untapping)</option>
                  <option value="Political/Interactive">Political/Interactive (Voting, choices, group play)</option>
                </select>
              </div>

              <div className="form-group">
                <label className="form-label">Target Power Bracket (Tier: {bracket})</label>
                <input 
                  type="range" 
                  min="1" 
                  max="5" 
                  className="text-input" 
                  value={bracket}
                  onChange={(e) => setBracket(parseInt(e.target.value))}
                  style={{ height: '8px', padding: 0 }}
                />
                <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: '0.65rem', marginTop: '4px', color: 'var(--text-accent)' }}>
                  <span>1: Exhibition</span>
                  <span>2: Battlecruiser</span>
                  <span>3: Clash</span>
                  <span>4: High-Power</span>
                  <span>5: Unlimited</span>
                </div>
              </div>

              <div className="form-group">
                <label className="form-label">Paste Decklist</label>
                <textarea 
                  className="textarea-input"
                  value={decklist}
                  onChange={(e) => {
                    setDecklist(e.target.value);
                    setHasInteracted(true);
                  }}
                  onFocus={() => {
                    if (!hasInteracted) {
                      setDecklist("");
                      setHasInteracted(true);
                    }
                  }}
                  placeholder="1 Sol Ring&#10;1 Arcane Signet..."
                />
              </div>

              <button 
                className="btn-action" 
                onClick={handleAnalyze}
                disabled={loading}
              >
                {loading ? 'Analyzing...' : 'Analyze Deck'}
              </button>
            </div>
          </div>

        {/* Thematic Cohesion Dashboard */}
        <div className="tab-panel" style={{ display: activeTab === 'cohesion' ? 'block' : 'none' }}>
          <h2>Thematic Cohesion Dashboard</h2>

          {loading ? (
            <div className="loader-container">
              <div className="loader-spinner"></div>
              <p>Analyzing {commander ? `"${commander}"` : 'deck'} cohesion & themes...</p>
            </div>
          ) : !analyzed || !results ? (
            <div className="empty-state">
              <div className="empty-icon">🔮</div>
              <h3>No Analysis Loaded</h3>
              <p>Weave a deck with AI or audit an existing decklist to see cohesion insights.</p>
              <div style={{ display: 'flex', gap: '10px', justifyContent: 'center', marginTop: '16px', flexWrap: 'wrap' }}>
                <button 
                  className="btn" 
                  onClick={() => setActiveTab('builder')}
                  style={{ background: 'linear-gradient(135deg, #9333ea, #38bdf8)', color: '#fff', padding: '8px 16px', borderRadius: '8px', fontWeight: '600', cursor: 'pointer' }}
                >
                  ✨ Weave a Deck
                </button>
                <button 
                  className="btn" 
                  onClick={() => setActiveTab('input')}
                  style={{ background: 'rgba(255,255,255,0.08)', color: 'var(--text-main)', border: '1px solid var(--border-color)', padding: '8px 16px', borderRadius: '8px', cursor: 'pointer' }}
                >
                  📥 Audit Decklist
                </button>
                {decklist && decklist.trim() && (
                  <button 
                    className="btn" 
                    onClick={() => runDeckAnalysis(decklist, commander, bracket, false)}
                    style={{ background: 'rgba(56, 189, 248, 0.2)', border: '1px solid #38bdf8', color: '#38bdf8', padding: '8px 16px', borderRadius: '8px', cursor: 'pointer' }}
                  >
                    ⚡ Analyze "{commander || 'Current Deck'}"
                  </button>
                )}
              </div>
            </div>
          ) : (
            <div>
              {/* Active Deck Sync Banner */}
              <div style={{
                display: 'flex',
                alignItems: 'center',
                justifyContent: 'space-between',
                flexWrap: 'wrap',
                gap: '8px',
                padding: '8px 14px',
                marginBottom: '16px',
                borderRadius: '8px',
                background: 'rgba(147, 51, 234, 0.12)',
                border: '1px solid rgba(192, 132, 252, 0.3)'
              }}>
                <div style={{ display: 'flex', alignItems: 'center', gap: '8px', fontSize: '0.85rem' }}>
                  <span>✨</span>
                  <span>Active Deck: <strong style={{ color: 'var(--text-white)' }}>{commander}</strong></span>
                  <span style={{ opacity: 0.6 }}>•</span>
                  <span style={{ color: 'var(--text-accent)' }}>Bracket {bracket}</span>
                  <span style={{ opacity: 0.6 }}>•</span>
                  <span style={{ color: 'var(--text-accent)' }}>{results.totalCards} cards</span>
                </div>
                <div style={{ display: 'flex', gap: '6px' }}>
                  <button
                    type="button"
                    onClick={() => setActiveTab('builder')}
                    className="btn"
                    style={{ fontSize: '0.74rem', padding: '4px 10px', background: 'rgba(147, 51, 234, 0.25)', border: '1px solid #c084fc', color: '#f3e8ff', borderRadius: '6px', cursor: 'pointer' }}
                  >
                    Open in Weave Deck ✨
                  </button>
                  <button
                    type="button"
                    onClick={() => setActiveTab('stress')}
                    className="btn"
                    style={{ fontSize: '0.74rem', padding: '4px 10px', background: 'rgba(56, 189, 248, 0.2)', border: '1px solid #38bdf8', color: '#38bdf8', borderRadius: '6px', cursor: 'pointer' }}
                  >
                    View Stress Test 📊
                  </button>
                </div>
              </div>
                {/* CFP Matchmaking Dashboard */}
                <div className="card">
                  <div className="form-label" style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                    <span>Commander Brackets Matchmaking</span>
                    <span style={{ fontSize: '0.8rem', backgroundColor: 'var(--bg-input)', padding: '2px 8px', borderRadius: '12px', color: 'var(--text-accent)' }}>
                      Target: Bracket {bracket}
                    </span>
                  </div>

                  <div className="theme-row" style={{ marginTop: '10px' }}>
                    <span>Game Changers List:</span>
                    <span style={{ 
                      fontWeight: 'bold', 
                      color: results.ix.gameChangersFound.length > (bracket === 3 ? 3 : (bracket === 4 ? 6 : (bracket === 5 ? 999 : 0))) ? 'var(--color-red)' : 'var(--color-green)'
                    }}>
                      {results.ix.gameChangersFound.length} / {bracket === 3 ? '3' : (bracket === 4 ? '6' : (bracket === 5 ? 'Unlimited' : '0'))} allowed
                    </span>
                  </div>
                  <div className="theme-row" style={{ marginTop: '6px' }}>
                    <span>Permanent Fast Mana:</span>
                    <span style={{
                      fontWeight: 'bold',
                      color: (results.ix.permanentFastManaFound?.length || 0) > (bracket === 4 ? 3 : (bracket === 5 ? 999 : 0)) ? 'var(--color-red)' : 'var(--color-green)'
                    }}>
                      {results.ix.permanentFastManaFound?.length || 0} / {bracket === 4 ? '3' : (bracket === 5 ? 'Unlimited' : '0')} allowed
                    </span>
                  </div>

                  {results.ix.gameChangersFound.length > 0 && (
                    <div style={{ marginTop: '8px', fontSize: '0.85rem' }}>
                      <span style={{ color: 'var(--text-accent)', fontWeight: 'bold' }}>Game Changers:</span>{' '}
                      <span style={{ color: 'var(--text-white)' }}>{results.ix.gameChangersFound.join(", ")}</span>
                    </div>
                  )}

                  {results.ix.landDenialFound.length > 0 && (
                    <div style={{ marginTop: '8px', fontSize: '0.85rem' }}>
                      <span style={{ color: 'var(--text-accent)', fontWeight: 'bold' }}>Mass Land Denial:</span>{' '}
                      <span style={{ color: 'var(--text-white)' }}>{results.ix.landDenialFound.join(", ")}</span>
                    </div>
                  )}

                  {results.ix.extraTurnsFound.length > 0 && (
                    <div style={{ marginTop: '8px', fontSize: '0.85rem' }}>
                      <span style={{ color: 'var(--text-accent)', fontWeight: 'bold' }}>Extra-Turn Spells:</span>{' '}
                      <span style={{ color: 'var(--text-white)' }}>{results.ix.extraTurnsFound.join(", ")}</span>
                    </div>
                  )}

                  {results.ix.tutorsFound.length > 0 && (
                    <div style={{ marginTop: '8px', fontSize: '0.85rem' }}>
                      <span style={{ color: 'var(--text-accent)', fontWeight: 'bold' }}>Non-Land Tutors:</span>{' '}
                      <span style={{ color: 'var(--text-white)' }}>{results.ix.tutorsFound.join(", ")} ({results.ix.tutorsFound.length})</span>
                    </div>
                  )}
                </div>

                {/* Intentional Experience Warning Alerts */}
                {results.ix.alerts.length > 0 && (
                  <div className="card" style={{ border: '1px solid var(--color-orange)', backgroundColor: 'rgba(230, 126, 34, 0.05)' }}>
                    <div className="form-label" style={{ color: 'var(--color-orange)' }}>⚠️ Experience Warnings</div>
                    {results.ix.alerts.map((alert, i) => (
                      <div key={i} style={{ marginBottom: '8px', fontSize: '0.85rem', lineHeight: '1.4' }}>
                        <span style={{ fontWeight: 'bold', color: alert.type === 'warning' ? 'var(--color-red)' : 'var(--color-orange)' }}>
                          [{alert.title}]
                        </span>{' '}
                        {alert.message}
                      </div>
                    ))}
                  </div>
                )}

                {/* Cohesion Score card */}
                <div className="card" style={{ textAlign: 'center' }}>
                  <div className="form-label">Theme Cohesion Score</div>
                  <div className={`score-badge ${getCohesionStyleClass(results.cohesion.cohesion_score)}`}>
                    {results.cohesion.cohesion_score}/100
                  </div>
                  <p style={{ fontSize: '0.9rem', color: 'var(--text-accent)' }}>
                    Rating: {getCohesionText(results.cohesion.cohesion_score)}
                  </p>
                </div>

                {/* Flavor Profile card */}
                <div className="card">
                  <div className="form-label">Flavor Profile</div>
                  <div>
                    <p style={{ fontWeight: 'bold', color: results.flavor.flavorColor }}>
                      {results.flavor.flavorRating} ({results.flavor.spiceRatio}% Spice)
                    </p>
                    
                    {results.flavor.spicyCards.length > 0 && (
                      <div style={{ marginTop: '12px' }}>
                        <span style={{ fontSize: '0.8rem', fontWeight: 'bold', color: 'var(--text-accent)' }}>
                          Synergistic / Spicy Cards ({results.flavor.spicyCards.length}):
                        </span>
                        <div style={{ marginTop: '6px', maxHeight: '120px', overflowY: 'auto', paddingRight: '4px' }}>
                          {results.flavor.spicyCards.map((c, i) => (
                            <div key={i} className="clash-card-item" style={{ fontSize: '0.85rem', color: 'var(--text-white)', padding: '2px 0' }}>
                              ✦ {c}
                            </div>
                          ))}
                        </div>
                      </div>
                    )}
                  </div>
                </div>

                {/* 1. Commander Resource Engine Dossier */}
                {backendAnalysis?.resource_profile && (
                  <div className="card" style={{ border: '1px solid var(--accent-purple)', background: 'linear-gradient(135deg, rgba(106, 76, 147, 0.2), rgba(28, 15, 53, 0.8))' }}>
                    <div className="form-label" style={{ color: 'var(--text-accent)', display: 'flex', alignItems: 'center', gap: '8px' }}>
                      <span>⚡ Commander Operational Engine:</span>
                      <strong style={{ color: 'var(--text-white)' }}>{backendAnalysis.resource_profile.engine_type}</strong>
                    </div>
                    <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(200px, 1fr))', gap: '10px', marginTop: '10px' }}>
                      <div style={{ backgroundColor: 'var(--bg-input)', padding: '10px', borderRadius: '8px', borderLeft: '3px solid #3498db' }}>
                        <span style={{ fontSize: '0.7rem', color: '#3498db', fontWeight: 'bold', display: 'block', textTransform: 'uppercase' }}>Catalyst (Trigger)</span>
                        <span style={{ fontSize: '0.85rem', color: 'var(--text-white)' }}>{backendAnalysis.resource_profile.catalyst}</span>
                      </div>
                      <div style={{ backgroundColor: 'var(--bg-input)', padding: '10px', borderRadius: '8px', borderLeft: '3px solid #f39c12' }}>
                        <span style={{ fontSize: '0.7rem', color: '#f39c12', fontWeight: 'bold', display: 'block', textTransform: 'uppercase' }}>Yield (Resource)</span>
                        <span style={{ fontSize: '0.85rem', color: 'var(--text-white)' }}>{backendAnalysis.resource_profile.yield}</span>
                      </div>
                      <div style={{ backgroundColor: 'var(--bg-input)', padding: '10px', borderRadius: '8px', borderLeft: '3px solid #2ecc71' }}>
                        <span style={{ fontSize: '0.7rem', color: '#2ecc71', fontWeight: 'bold', display: 'block', textTransform: 'uppercase' }}>Payoff (Win Path)</span>
                        <span style={{ fontSize: '0.85rem', color: 'var(--text-white)' }}>{backendAnalysis.resource_profile.payoff}</span>
                      </div>
                    </div>
                  </div>
                )}

                {/* 1b. Plan Coherence & Orphan Diagnostics (Synergy Engine v2) */}
                {backendAnalysis?.coherence && (() => {
                  const coh = backendAnalysis.coherence;
                  const status = coh.coherence_status || (
                    Array.isArray(coh.primary_plan_events) && coh.primary_plan_events.length === 0 && coh.coherence_pct === 0
                      ? 'unmodeled_commander'
                      : 'normal'
                  );
                  const isGenericPlan = status === 'vanilla_generic' || status === 'unmodeled_commander';
                  const genericLabel = status === 'vanilla_generic'
                    ? 'Generic Plan (Vanilla Commander)'
                    : 'Generic Plan (Unmodeled Commander)';
                  return (
                  <div className="card" style={{ border: isGenericPlan ? '1px solid rgba(148, 163, 184, 0.4)' : '1px solid rgba(56, 189, 248, 0.4)' }}>
                    <div className="form-label" style={{ color: isGenericPlan ? 'var(--text-accent)' : '#38bdf8', display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: '8px' }}>
                      <span>🕸️ Plan Coherence (Producer / Consumer Graph)</span>
                      <span style={{ fontSize: '0.8rem', color: 'var(--text-white)', fontWeight: 'bold' }}>
                        {isGenericPlan ? genericLabel : `${coh.coherence_pct}% connected`}
                      </span>
                    </div>
                    {isGenericPlan ? (
                      <div style={{ marginTop: '10px', backgroundColor: 'var(--bg-input)', padding: '12px', borderRadius: '8px', fontSize: '0.82rem', color: 'var(--text-accent)', lineHeight: 1.5 }}>
                        {status === 'vanilla_generic'
                          ? 'This commander has no rules text to generate graph trigger→payoff edges. Rather than showing a misleading 0% score, this build is tuned as a curve-efficient generic deck (ramp, card draw, removal, and standalone combat threats).'
                          : 'This commander uses niche/unmodeled mechanics outside the current 51-event graph ontology. Rather than showing a misleading 0% score, the 99 prioritizes standalone role cards and format staples.'}
                      </div>
                    ) : (
                    <>
                    <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(150px, 1fr))', gap: '10px', marginTop: '10px' }}>
                      <div style={{ backgroundColor: 'var(--bg-input)', padding: '10px', borderRadius: '8px', textAlign: 'center' }}>
                        <div style={{ fontSize: '1.25rem', fontWeight: 'bold', color: '#38bdf8' }}>
                          {coh.coherence_pct}%
                        </div>
                        <div style={{ fontSize: '0.72rem', color: 'var(--text-accent)' }}>
                          {coh.connected_count}/{coh.nonland_count} Nonlands Connected
                        </div>
                      </div>
                      <div style={{ backgroundColor: 'var(--bg-input)', padding: '10px', borderRadius: '8px', textAlign: 'center' }}>
                        <div style={{ fontSize: '1.25rem', fontWeight: 'bold', color: 'var(--color-green)' }}>
                          {coh.direct_commander_edges_pct}%
                        </div>
                        <div style={{ fontSize: '0.72rem', color: 'var(--text-accent)' }}>
                          Direct Commander Edges
                        </div>
                      </div>
                      <div style={{ backgroundColor: 'var(--bg-input)', padding: '10px', borderRadius: '8px', textAlign: 'center' }}>
                        <div style={{ fontSize: '1.25rem', fontWeight: 'bold', color: coh.orphan_count > 12 ? 'var(--color-orange)' : 'var(--text-white)' }}>
                          {coh.orphan_count}
                        </div>
                        <div style={{ fontSize: '0.72rem', color: 'var(--text-accent)' }}>
                          Orphan Cards (0 Plan Edges)
                        </div>
                      </div>
                    </div>
                    {Array.isArray(coh.orphans) && coh.orphans.length > 0 && (
                      <div style={{ marginTop: '10px' }}>
                        <div style={{ fontSize: '0.75rem', color: 'var(--text-accent)', marginBottom: '6px' }}>
                          Orphans (standalone role cards or zero-edge filler){typeof coh.synergy_orphan_count === 'number' ? ` · ${coh.synergy_orphan_count} in synergy slots` : ''}:
                        </div>
                        <div style={{ display: 'flex', flexWrap: 'wrap', gap: '6px' }}>
                          {coh.orphans.map((orphanName, i) => (
                            <CardTooltip key={i} name={orphanName}>
                              <span style={{ backgroundColor: 'rgba(230, 126, 34, 0.14)', color: 'var(--color-orange)', border: '1px solid rgba(230, 126, 34, 0.35)', padding: '3px 8px', borderRadius: '6px', fontSize: '0.76rem', cursor: 'pointer' }}>
                                {orphanName}
                              </span>
                            </CardTooltip>
                          ))}
                        </div>
                      </div>
                    )}
                    </>
                    )}
                  </div>
                  );
                })()}

                {/* 2. Tactical Cut Recommendations & 1-Click Swap */}
                {backendAnalysis?.cuts?.length > 0 && (
                  <div className="card" style={{ border: '1px solid var(--color-orange)', backgroundColor: 'rgba(230, 126, 34, 0.05)' }}>
                    <div className="form-label" style={{ color: 'var(--color-orange)', display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                      <span>✂️ Tactical Cut Recommendations ({backendAnalysis.cuts.length})</span>
                      <span style={{ fontSize: '0.75rem', color: 'var(--text-accent)' }}>1-Click Upgrade</span>
                    </div>
                    <div style={{ display: 'grid', gap: '10px', marginTop: '10px' }}>
                      {backendAnalysis.cuts.map((cut, idx) => (
                        <div key={idx} style={{ backgroundColor: 'var(--bg-input)', padding: '12px', borderRadius: '8px', borderLeft: '3px solid var(--color-orange)' }}>
                          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: '8px' }}>
                            <div>
                              <CardTooltip name={cut.card}>
                                <strong style={{ color: 'var(--color-red)', fontSize: '0.95rem', cursor: 'pointer', textDecoration: 'underline', textUnderlineOffset: '2px' }}>
                                  {cut.card}
                                </strong>
                              </CardTooltip>
                              <span style={{ marginLeft: '8px', fontSize: '0.75rem', backgroundColor: 'var(--bg-panel)', padding: '2px 6px', borderRadius: '4px', color: 'var(--text-accent)' }}>
                                {cut.cmc} CMC
                              </span>
                            </div>
                            {cut.suggested_replacement && (
                              <button
                                className="btn-action"
                                style={{
                                  padding: '4px 12px',
                                  fontSize: '0.75rem',
                                  width: 'auto',
                                  margin: 0,
                                  backgroundColor: 'var(--accent-purple)',
                                  borderRadius: '6px'
                                }}
                                onClick={() => handleSwapCard(cut.card, cut.suggested_replacement)}
                              >
                                Swap for{' '}
                                <CardTooltip name={cut.suggested_replacement}>
                                  <strong style={{ textDecoration: 'underline', textUnderlineOffset: '2px' }}>
                                    {cut.suggested_replacement}
                                  </strong>
                                </CardTooltip>{' '}
                                ➔
                              </button>
                            )}
                          </div>
                          <p style={{ fontSize: '0.82rem', color: 'var(--text-main)', marginTop: '6px', lineHeight: '1.4' }}>
                            {cut.reason}
                          </p>
                        </div>
                      ))}
                    </div>
                  </div>
                )}

                {/* 3. Load-Bearing Pillars (Protected from Cuts) */}
                {backendAnalysis?.protected_pillars?.length > 0 && (
                  <div className="card" style={{ border: '1px solid rgba(39, 174, 96, 0.4)' }}>
                    <div className="form-label" style={{ color: 'var(--color-green)' }}>
                      🛡️ Load-Bearing Pillars (Protected from Cuts)
                    </div>
                    <div style={{ display: 'flex', flexWrap: 'wrap', gap: '8px', marginTop: '8px' }}>
                      {backendAnalysis.protected_pillars.map((pillar, i) => (
                        <CardTooltip key={i} name={pillar}>
                          <span style={{ backgroundColor: 'rgba(39, 174, 96, 0.15)', color: 'var(--color-green)', border: '1px solid rgba(39, 174, 96, 0.3)', padding: '4px 10px', borderRadius: '6px', fontSize: '0.8rem', fontWeight: '500', cursor: 'pointer' }}>
                            ✓ {pillar}
                          </span>
                        </CardTooltip>
                      ))}
                    </div>
                  </div>
                )}

                {/* 4. Mana Consistency & Hypergeometric Probability */}
                {backendAnalysis?.deck_stats && (
                  <div className="card">
                    <div className="form-label">📊 Mana Consistency (Karsten Hypergeometric Probability)</div>
                    <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(180px, 1fr))', gap: '10px', margin: '10px 0' }}>
                      <div style={{ backgroundColor: 'var(--bg-input)', padding: '12px', borderRadius: '8px', textAlign: 'center' }}>
                        <div style={{ fontSize: '1.4rem', fontWeight: 'bold', color: 'var(--color-green)' }}>
                          {backendAnalysis.deck_stats.hypergeometric_consistency?.p_3_lands_turn_3 || 'N/A'}
                        </div>
                        <div style={{ fontSize: '0.75rem', color: 'var(--text-accent)', marginTop: '2px' }}>
                          Probability of ≥3 Lands on Turn 3
                        </div>
                      </div>
                      <div style={{ backgroundColor: 'var(--bg-input)', padding: '12px', borderRadius: '8px', textAlign: 'center' }}>
                        <div style={{ fontSize: '1.4rem', fontWeight: 'bold', color: 'var(--color-green)' }}>
                          {backendAnalysis.deck_stats.hypergeometric_consistency?.p_land_and_ramp_turn_2 || 'N/A'}
                        </div>
                        <div style={{ fontSize: '0.75rem', color: 'var(--text-accent)', marginTop: '2px' }}>
                          Probability of Turn-2 Mana Ramp
                        </div>
                      </div>
                    </div>
                    <div style={{ display: 'flex', justifyContent: 'space-between', flexWrap: 'wrap', gap: '8px', fontSize: '0.8rem', marginTop: '8px', color: 'var(--text-accent)', borderTop: '1px solid var(--border-purple)', paddingTop: '8px' }}>
                      <span><strong>Avg CMC:</strong> {backendAnalysis.deck_stats.avg_cmc}</span>
                      <span><strong>Lands:</strong> {backendAnalysis.deck_stats.roles?.lands || 0}</span>
                      <span><strong>Ramp:</strong> {backendAnalysis.deck_stats.roles?.ramp || 0}</span>
                      <span><strong>Draw:</strong> {backendAnalysis.deck_stats.roles?.draw || 0}</span>
                      <span><strong>Answers:</strong> {backendAnalysis.deck_stats.roles?.removal || 0}</span>
                    </div>
                  </div>
                )}

                {/* Theme Breakdowns card */}
                <div className="card">
                  <div className="form-label">Thematic Clusters</div>
                  
                  <div className="list-header">Creature Subtypes</div>
                  {Object.keys(results.cohesion.subtype_counts).length > 0 ? (
                    Object.entries(results.cohesion.subtype_counts).map(([sub, count]) => (
                      <div key={sub} className="theme-row">
                        <span style={{ textTransform: 'capitalize' }}>{sub}</span>
                        <span className="theme-count">{count}</span>
                      </div>
                    ))
                  ) : (
                    <p style={{ fontSize: '0.85rem', color: 'var(--text-accent)', padding: '6px 0' }}>None</p>
                  )}

                  <div className="list-header">Mechanical Themes</div>
                  {Object.keys(results.cohesion.theme_counts).length > 0 ? (
                    Object.entries(results.cohesion.theme_counts).map(([theme, count]) => (
                      <div key={theme} className="theme-row">
                        <span>{theme}</span>
                        <span className="theme-count">{count}</span>
                      </div>
                    ))
                  ) : (
                    <p style={{ fontSize: '0.85rem', color: 'var(--text-accent)', padding: '6px 0' }}>None</p>
                  )}
                </div>
              </div>
            )}
          </div>

        {/* Engine Stress-Tester Dashboard */}
        <div className="tab-panel" style={{ display: activeTab === 'stress' ? 'block' : 'none' }}>
          <h2>Engine Stress-Tester Dashboard</h2>

          {loading ? (
            <div className="loader-container">
              <div className="loader-spinner"></div>
              <p>Calculating engine statistics for {commander ? `"${commander}"` : 'deck'}...</p>
            </div>
          ) : !analyzed || !results ? (
            <div className="empty-state">
              <div className="empty-icon">📊</div>
              <h3>No Stress Analysis Loaded</h3>
              <p>Weave a deck with AI or audit an existing decklist to see stress testing & CDI metrics.</p>
              <div style={{ display: 'flex', gap: '10px', justifyContent: 'center', marginTop: '16px', flexWrap: 'wrap' }}>
                <button 
                  className="btn" 
                  onClick={() => setActiveTab('builder')}
                  style={{ background: 'linear-gradient(135deg, #9333ea, #38bdf8)', color: '#fff', padding: '8px 16px', borderRadius: '8px', fontWeight: '600', cursor: 'pointer' }}
                >
                  ✨ Weave a Deck
                </button>
                <button 
                  className="btn" 
                  onClick={() => setActiveTab('input')}
                  style={{ background: 'rgba(255,255,255,0.08)', color: 'var(--text-main)', border: '1px solid var(--border-color)', padding: '8px 16px', borderRadius: '8px', cursor: 'pointer' }}
                >
                  📥 Audit Decklist
                </button>
                {decklist && decklist.trim() && (
                  <button 
                    className="btn" 
                    onClick={() => runDeckAnalysis(decklist, commander, bracket, false)}
                    style={{ background: 'rgba(56, 189, 248, 0.2)', border: '1px solid #38bdf8', color: '#38bdf8', padding: '8px 16px', borderRadius: '8px', cursor: 'pointer' }}
                  >
                    ⚡ Analyze "{commander || 'Current Deck'}"
                  </button>
                )}
              </div>
            </div>
          ) : (
            <div>
              {/* Active Deck Sync Banner */}
              <div style={{
                display: 'flex',
                alignItems: 'center',
                justifyContent: 'space-between',
                flexWrap: 'wrap',
                gap: '8px',
                padding: '8px 14px',
                marginBottom: '16px',
                borderRadius: '8px',
                background: 'rgba(56, 189, 248, 0.12)',
                border: '1px solid rgba(56, 189, 248, 0.3)'
              }}>
                <div style={{ display: 'flex', alignItems: 'center', gap: '8px', fontSize: '0.85rem' }}>
                  <span>📊</span>
                  <span>Stress testing: <strong style={{ color: 'var(--text-white)' }}>{commander}</strong></span>
                  <span style={{ opacity: 0.6 }}>•</span>
                  <span style={{ color: 'var(--text-accent)' }}>Bracket {bracket}</span>
                  <span style={{ opacity: 0.6 }}>•</span>
                  <span style={{ color: 'var(--text-accent)' }}>{results.totalCards} cards</span>
                </div>
                <div style={{ display: 'flex', gap: '6px' }}>
                  <button
                    type="button"
                    onClick={() => setActiveTab('cohesion')}
                    className="btn"
                    style={{ fontSize: '0.74rem', padding: '4px 10px', background: 'rgba(147, 51, 234, 0.25)', border: '1px solid #c084fc', color: '#f3e8ff', borderRadius: '6px', cursor: 'pointer' }}
                  >
                    View Cohesion 🔮
                  </button>
                  <button
                    type="button"
                    onClick={() => setActiveTab('builder')}
                    className="btn"
                    style={{ fontSize: '0.74rem', padding: '4px 10px', background: 'rgba(56, 189, 248, 0.2)', border: '1px solid #38bdf8', color: '#38bdf8', borderRadius: '6px', cursor: 'pointer' }}
                  >
                    Open in Weave Deck ✨
                  </button>
                </div>
              </div>
                {/* CDI Dashboard card */}
                <div className="card">
                  <div className="metric-row">
                    <div className="metric-header">
                      <span className="metric-title" style={{ color: 'var(--text-accent)' }}>Commander Dependency (CDI)</span>
                      <span className="metric-value" style={{ color: results.stress.cdiRating === 'HIGH' ? 'var(--color-red)' : results.stress.cdiRating === 'MEDIUM' ? 'var(--color-orange)' : 'var(--color-green)' }}>
                        {results.stress.cdiRating} ({results.stress.cdiScore}/100)
                      </span>
                    </div>
                    <p style={{ fontSize: '0.85rem', color: 'var(--text-main)', marginTop: '4px', lineHeight: '1.4' }}>
                      Maps how heavily the 99 payoffs rely on the commander generator to execute their strategy.
                    </p>

                    {results.stress.glassCannonAlert && (
                      <div style={{ marginTop: '12px', padding: '10px', backgroundColor: 'rgba(226, 74, 74, 0.1)', border: '1px solid var(--color-red)', borderRadius: '6px', fontSize: '0.8rem', color: 'var(--color-red)', fontWeight: 'bold' }}>
                        [!] Glass Cannon Alert: High CDI, but deck has less than 8 protection spells ({results.stress.protectionCount} found). Add more protective cards!
                      </div>
                    )}
                  </div>
                </div>

                {/* 1. Fragility Index card */}
                <div className="card">
                  <div className="metric-row">
                    <div className="metric-header">
                      <span className="metric-title" style={{ color: 'var(--text-accent)' }}>1. Fragility Index</span>
                      <span className="metric-value" style={{ color: results.stress.fragilityColor }}>
                        {results.stress.fragilityRating}
                      </span>
                    </div>
                    <p style={{ fontSize: '0.9rem', marginBottom: '8px', color: 'var(--text-main)' }}>
                      Adjusted Score: {results.stress.adjustedFragility.toFixed(2)} (Average: {results.stress.avgFragility.toFixed(2)})
                    </p>
                    <p style={{ fontSize: '0.8rem', color: 'var(--text-accent)', lineHeight: '1.4' }}>
                      Permanents: Creatures ({results.stress.creaturesCount}) | Artifacts ({results.stress.artifactsCount}) | Enchantments ({results.stress.enchantmentsCount}) | Planeswalkers ({results.stress.planeswalkersCount}) | Protection Spells ({results.stress.protectionCount})
                    </p>
                    
                    {results.stress.adjustedFragility >= 0.6 && (
                      <div style={{ marginTop: '12px', padding: '10px', backgroundColor: 'rgba(226, 74, 74, 0.1)', border: '1px solid var(--color-red)', borderRadius: '6px', fontSize: '0.8rem', color: 'var(--color-red)', fontWeight: 'bold' }}>
                        [!] WARNING: High risk of board wipe disruption. Consider adding more protection.
                      </div>
                    )}
                  </div>
                </div>

                {/* 2. Multiplayer Table-Pressure card */}
                <div className="card">
                  <div className="metric-row">
                    <div className="metric-header">
                      <span className="metric-title" style={{ color: 'var(--text-accent)' }}>2. Multiplayer Table-Pressure</span>
                      <span className="metric-value">{results.stress.tablePressureScore}%</span>
                    </div>
                    
                    <div className="progress-container" style={{ margin: '8px 0 16px 0' }}>
                      <div 
                        className="progress-fill" 
                        style={{ 
                          width: `${results.stress.tablePressureScore}%`,
                          backgroundColor: results.stress.tablePressureScore >= 70 ? 'var(--color-red)' : results.stress.tablePressureScore >= 40 ? 'var(--color-orange)' : 'var(--color-green)'
                        }}
                      ></div>
                      <span className="progress-text">Pressure Rating: {results.stress.tablePressureScore}%</span>
                    </div>
                    
                    <div className="form-label" style={{ fontSize: '0.8rem', marginBottom: '6px' }}>Scaling Multiplayer Spells ({results.stress.scalingSpells.length})</div>
                    {results.stress.scalingSpells.length > 0 ? (
                      <div className="scrolling-list">
                        {results.stress.scalingSpells.map((spell, i) => (
                          <div key={i} className="list-item">{spell}</div>
                        ))}
                      </div>
                    ) : (
                      <p style={{ fontSize: '0.85rem', color: 'var(--text-accent)' }}>None found.</p>
                    )}
                  </div>
                </div>

                {/* 3. Draw Consistency card */}
                <div className="card">
                  <div className="metric-row">
                    <div className="metric-header">
                      <span className="metric-title" style={{ color: 'var(--text-accent)' }}>3. Engine Consistency</span>
                      <span className="metric-value" style={{ color: results.stress.consistencyColor }}>
                        {results.stress.consistencyRating}
                      </span>
                    </div>
                    <p style={{ fontSize: '1.2rem', fontWeight: 'bold', color: 'var(--text-white)', margin: '4px 0' }}>
                      Draw Probability: {(results.stress.jointProb * 100).toFixed(1)}%
                    </p>
                    <p style={{ fontSize: '0.85rem', color: 'var(--text-accent)', lineHeight: '1.4' }}>
                      Probability of drawing &ge;3 lands, &ge;1 ramp spell, and &ge;1 draw spell by turn 6 (sample of 13 cards).
                    </p>

                    {(results.stress.commanderFulfillsRamp || results.stress.commanderFulfillsDraw) && (
                      <div style={{ margin: '10px 0', padding: '8px', backgroundColor: 'rgba(39, 174, 96, 0.08)', borderRadius: '6px', fontSize: '0.8rem', color: 'var(--color-green)' }}>
                        {results.stress.commanderFulfillsRamp && "✓ Commander fulfills RAMP engine (Guaranteed Turn 0 draw: reduced 99 requirement by 25%)\n"}
                        {results.stress.commanderFulfillsDraw && "✓ Commander fulfills DRAW engine (Guaranteed Turn 0 draw: reduced 99 requirement by 25%)"}
                      </div>
                    )}

                    <p style={{ fontSize: '0.8rem', color: 'var(--text-accent)', marginTop: '8px' }}>
                      Core Ingestion: Lands ({results.stress.landsCount}/37 target) | Ramp ({results.stress.rampCount}/{results.stress.rampTarget} target) | Draw ({results.stress.drawCount}/{results.stress.drawTarget} target)
                    </p>
                  </div>
                </div>
              </div>
            )}
          </div>

        {/* Proactive Spice Injector */}
        <div className="tab-panel" style={{ display: activeTab === 'spice' ? 'block' : 'none' }}>
          <h2>Proactive Spice Injector</h2>

          {loading ? (
            <div className="loader-container">
              <div className="loader-spinner"></div>
              <p>Searching for broken chains in {commander ? `"${commander}"` : 'deck'}...</p>
            </div>
          ) : !analyzed || !results ? (
            <div className="empty-state">
              <div className="empty-icon">🌶️</div>
              <h3>No Spice Analysis Loaded</h3>
              <p>Weave a deck with AI or audit an existing decklist to see broken synergy chains & spice recommendations.</p>
              <div style={{ display: 'flex', gap: '10px', justifyContent: 'center', marginTop: '16px', flexWrap: 'wrap' }}>
                <button 
                  className="btn" 
                  onClick={() => setActiveTab('builder')}
                  style={{ background: 'linear-gradient(135deg, #9333ea, #38bdf8)', color: '#fff', padding: '8px 16px', borderRadius: '8px', fontWeight: '600', cursor: 'pointer' }}
                >
                  ✨ Weave a Deck
                </button>
                <button 
                  className="btn" 
                  onClick={() => setActiveTab('input')}
                  style={{ background: 'rgba(255,255,255,0.08)', color: 'var(--text-main)', border: '1px solid var(--border-color)', padding: '8px 16px', borderRadius: '8px', cursor: 'pointer' }}
                >
                  📥 Audit Decklist
                </button>
                {decklist && decklist.trim() && (
                  <button 
                    className="btn" 
                    onClick={() => runDeckAnalysis(decklist, commander, bracket, false)}
                    style={{ background: 'rgba(56, 189, 248, 0.2)', border: '1px solid #38bdf8', color: '#38bdf8', padding: '8px 16px', borderRadius: '8px', cursor: 'pointer' }}
                  >
                    ⚡ Analyze "{commander || 'Current Deck'}"
                  </button>
                )}
              </div>
            </div>
          ) : (
            <div>
              {/* Active Deck Sync Banner */}
              <div style={{
                display: 'flex',
                alignItems: 'center',
                justifyContent: 'space-between',
                flexWrap: 'wrap',
                gap: '8px',
                padding: '8px 14px',
                marginBottom: '16px',
                borderRadius: '8px',
                background: 'rgba(239, 68, 68, 0.12)',
                border: '1px solid rgba(239, 68, 68, 0.3)'
              }}>
                <div style={{ display: 'flex', alignItems: 'center', gap: '8px', fontSize: '0.85rem' }}>
                  <span>🌶️</span>
                  <span>Injecting spice for: <strong style={{ color: 'var(--text-white)' }}>{commander}</strong></span>
                  <span style={{ opacity: 0.6 }}>•</span>
                  <span style={{ color: 'var(--text-accent)' }}>Bracket {bracket}</span>
                  <span style={{ opacity: 0.6 }}>•</span>
                  <span style={{ color: 'var(--text-accent)' }}>{results.totalCards} cards</span>
                </div>
                <div style={{ display: 'flex', gap: '6px' }}>
                  <button
                    type="button"
                    onClick={() => setActiveTab('cohesion')}
                    className="btn"
                    style={{ fontSize: '0.74rem', padding: '4px 10px', background: 'rgba(147, 51, 234, 0.25)', border: '1px solid #c084fc', color: '#f3e8ff', borderRadius: '6px', cursor: 'pointer' }}
                  >
                    View Cohesion 🔮
                  </button>
                  <button
                    type="button"
                    onClick={() => setActiveTab('builder')}
                    className="btn"
                    style={{ fontSize: '0.74rem', padding: '4px 10px', background: 'rgba(56, 189, 248, 0.2)', border: '1px solid #38bdf8', color: '#38bdf8', borderRadius: '6px', cursor: 'pointer' }}
                  >
                    Open in Weave Deck ✨
                  </button>
                </div>
              </div>

              {brokenChains.length === 0 ? (
                <div className="card" style={{ textAlign: 'center', padding: '30px 20px' }}>
                  <div style={{ fontSize: '2.5rem', marginBottom: '12px' }}>✓</div>
                  <h3>All Theme Chains Intact</h3>
                  <p style={{ fontSize: '0.9rem', color: 'var(--text-accent)', marginTop: '8px' }}>
                    Your generators (cards placing counters/creating tokens) and payoffs (doubling season/aristocrat outlets) are perfectly balanced!
                  </p>
                </div>
              ) : (
              <div>
                {/* Selector for broken chains */}
                <div className="form-group">
                  <label className="form-label">Select Broken Chain to Fix</label>
                  <select 
                    className="text-input"
                    value={selectedChainIndex}
                    onChange={(e) => handleSelectChain(parseInt(e.target.value))}
                  >
                    {brokenChains.map((chain, i) => (
                      <option key={i} value={i}>{chain.theme}: {chain.reason}</option>
                    ))}
                  </select>
                </div>

                <div className="card" style={{ border: '1px solid var(--color-orange)', backgroundColor: 'rgba(230, 126, 34, 0.03)' }}>
                  <div className="form-label" style={{ color: 'var(--color-orange)' }}>Broken Chain Analysis</div>
                  <p style={{ fontSize: '0.9rem', lineHeight: '1.4' }}>
                    Loreweaver identified that your deck supports the <strong>{brokenChains[selectedChainIndex].theme}</strong> theme, but lacks sufficient <strong>{brokenChains[selectedChainIndex].missingType}s</strong> to execute it reliably.
                  </p>
                  {spiceLoading ? (
                    <div style={{ marginTop: '12px', fontSize: '0.85rem', color: 'var(--text-accent)' }}>
                      Searching for non-staple spice suggestions to fix this chain...
                    </div>
                  ) : spiceRecommendations.length > 0 ? (
                    <div style={{ marginTop: '14px' }}>
                      <div style={{ fontSize: '0.8rem', fontWeight: 'bold', color: 'var(--text-accent)', marginBottom: '8px' }}>
                        Suggested Cards to Complete This Chain:
                      </div>
                      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(220px, 1fr))', gap: '8px' }}>
                        {spiceRecommendations.map((card, idx) => (
                          <CardTooltip key={idx} card={card} name={card.name} style={{ display: 'block' }}>
                            <div style={{ padding: '8px 10px', backgroundColor: 'var(--bg-input)', borderRadius: '6px', fontSize: '0.85rem', cursor: 'pointer' }}>
                              <div style={{ fontWeight: 'bold', color: 'var(--text-white)', display: 'flex', justifyContent: 'space-between' }}>
                                <span>{card.name}</span>
                                <span style={{ color: 'var(--text-accent)' }}>{card.mana_cost}</span>
                              </div>
                              <div style={{ fontSize: '0.75rem', color: 'var(--text-accent)', fontStyle: 'italic', marginTop: '2px' }}>
                                {card.type_line}{card.edhrec_rank ? ` (Rank #${card.edhrec_rank})` : ''}
                              </div>
                            </div>
                          </CardTooltip>
                        ))}
                      </div>
                    </div>
                  ) : null}
                </div>

                <div className="card">
                  <div className="form-label">Commander Recommendations</div>
                  <div className="form-group">
                    <label className="form-label">Commander Search</label>
                    <input
                      type="text"
                      className="text-input"
                      value={commanderQuery}
                      onChange={(e) => setCommanderQuery(e.target.value)}
                      onKeyDown={(e) => {
                        if (e.key === 'Enter') {
                          e.preventDefault();
                          handleCommanderSearch();
                        }
                      }}
                      placeholder="Type a commander name and press Enter"
                    />
                  </div>

                  <div className="form-group">
                    <label className="form-label">Flavor Dial: {spiceLevel}</label>
                    <input
                      type="range"
                      min="0"
                      max="100"
                      className="text-input"
                      value={spiceLevel}
                      onChange={(e) => {
                        const nextSpiceLevel = parseInt(e.target.value, 10);
                        setSpiceLevel(nextSpiceLevel);

                        const nextCommander = commanderQuery.trim();
                        if (nextCommander) {
                          setRequestedCommander(nextCommander);
                          setHasRequestedRecommendations(true);
                        }
                      }}
                      style={{ height: '8px', padding: 0 }}
                    />
                  </div>

                  {!hasRequestedRecommendations ? (
                    <p style={{ fontSize: '0.9rem', color: 'var(--text-accent)' }}>
                      Press Enter in the search bar to load backend recommendations.
                    </p>
                  ) : recommendationLoading ? (
                    <div className="loader-container">
                      <div className="loader-spinner"></div>
                      <p>Fetching commander recommendations from the backend...</p>
                    </div>
                  ) : recommendationError ? (
                    <p style={{ fontSize: '0.9rem', color: 'var(--color-red)' }}>{recommendationError}</p>
                  ) : recommendationLanes.length > 0 ? (
                    <div style={{ display: 'grid', gap: '16px' }}>
                      {recommendationLanes.map((lane) => (
                        <section key={lane.title} className="card" style={{ marginBottom: 0 }}>
                          <div className="form-label" style={{ marginBottom: '12px' }}>{lane.title}</div>
                          <div style={{ display: 'flex', gap: '16px', overflowX: 'auto', paddingBottom: '12px' }}>
                            {lane.cards.map((card, idx) => (
                              <CardTooltip
                                key={`${lane.title}-${card.name}-${idx}`}
                                card={card}
                                name={card.name}
                                style={{ flex: '0 0 280px', display: 'flex' }}
                              >
                                <div
                                  className="card"
                                  style={{
                                    width: '100%',
                                    marginBottom: 0,
                                    border: '1px solid var(--border-purple)',
                                    backgroundColor: 'var(--bg-panel)',
                                    cursor: 'pointer'
                                  }}
                                >
                                  <div
                                    style={{
                                      width: '100%',
                                      aspectRatio: '3 / 4',
                                      overflow: 'hidden',
                                      borderRadius: '12px',
                                      marginBottom: '12px',
                                      backgroundColor: 'rgba(255, 255, 255, 0.04)',
                                      border: '1px solid rgba(255, 255, 255, 0.08)'
                                    }}
                                  >
                                    <img
                                      src={card.image_url || CARD_BACK_FALLBACK}
                                      alt={card.name}
                                      className="h-full w-full object-cover"
                                      style={{ width: '100%', height: '100%', objectFit: 'cover', display: 'block' }}
                                      onError={(event) => {
                                        if (event.currentTarget.src !== CARD_BACK_FALLBACK) {
                                          event.currentTarget.src = CARD_BACK_FALLBACK;
                                        }
                                      }}
                                    />
                                  </div>
                                  <h3 style={{ fontSize: '1rem', color: 'var(--text-white)', display: 'flex', justifyContent: 'space-between' }}>
                                    <span>{card.name}</span>
                                    <span style={{ fontSize: '0.85rem', color: 'var(--text-accent)' }}>{card.mana_cost}</span>
                                  </h3>
                                  <p style={{ fontSize: '0.75rem', color: 'var(--text-accent)', marginBottom: '8px', fontStyle: 'italic' }}>
                                    {card.type_line}{card.edhrec_rank ? ` (Rank #${card.edhrec_rank})` : ''}
                                  </p>
                                  <p style={{ fontSize: '0.8rem', lineHeight: '1.4', color: 'var(--text-main)' }}>
                                    {card.oracle_text}
                                  </p>
                                </div>
                              </CardTooltip>
                            ))}
                          </div>
                        </section>
                      ))}
                    </div>
                  ) : (
                    <p style={{ fontSize: '0.9rem', color: 'var(--text-accent)' }}>No recommendations returned for that commander and flavor level.</p>
                  )}
                </div>
              </div>
            )}
            </div>
          )}
        </div>

        {/* Video Decks / Link Hub */}
        <div className="tab-panel" style={{ padding: 0, display: activeTab === 'links' ? 'block' : 'none' }}>
          <CreatorLinkHub
            onOpenDeck={(params) => {
              setArchitectParams(params);
              setActiveTab('builder');
            }}
            onGoToBuilder={() => setActiveTab('builder')}
          />
        </div>

        {/* Weave Deck / Architect */}
        <div className="tab-panel" style={{ padding: 0, display: activeTab === 'builder' ? 'block' : 'none' }}>
          <DeckArchitect 
            initialParams={architectParams}
            onClearInitialParams={() => setArchitectParams(null)}
            onAnalyzeDeck={handleLoadArchitectDeck}
            activeDeckResult={activeWovenDeck}
            onDeckChange={handleWovenDeckChange}
          />
        </div>
      </main>

      {/* Balanced 5-tab Bottom Nav with prominent Builder hero in the center */}
      <nav className="bottom-nav">
        <button 
          className={`nav-tab ${activeTab === 'input' ? 'active' : ''}`}
          onClick={() => setActiveTab('input')}
        >
          <span className="nav-icon">📥</span>
          <span>Audit</span>
        </button>
        <button 
          className={`nav-tab ${activeTab === 'cohesion' ? 'active' : ''}`}
          onClick={() => setActiveTab('cohesion')}
        >
          <span className="nav-icon">🔮</span>
          <span>Cohesion</span>
        </button>

        {/* Center Prominent Hero Builder Button */}
        <button 
          className={`nav-tab nav-tab-hero ${activeTab === 'builder' ? 'active' : ''}`}
          onClick={() => setActiveTab('builder')}
        >
          <span className="nav-icon">✨</span>
          <span>Weave Deck</span>
        </button>

        <button 
          className={`nav-tab ${activeTab === 'stress' ? 'active' : ''}`}
          onClick={() => setActiveTab('stress')}
        >
          <span className="nav-icon">📊</span>
          <span>Stress</span>
        </button>
        <button 
          className={`nav-tab ${activeTab === 'spice' ? 'active' : ''}`}
          onClick={() => setActiveTab('spice')}
        >
          <span className="nav-icon">🌶️</span>
          <span>Spice</span>
        </button>
      </nav>

      {/* Footer */}
      <footer style={{ textAlign: 'center', padding: '10px 12px', fontSize: '0.74rem', color: 'var(--text-muted)', display: 'flex', flexDirection: 'column', alignItems: 'center', gap: '6px' }}>
        <div>
          <button
            onClick={() => setIsSupportModalOpen(true)}
            style={{
              background: 'none',
              border: 'none',
              color: 'var(--text-accent)',
              cursor: 'pointer',
              fontSize: '0.75rem',
              fontWeight: '600',
              textDecoration: 'underline',
              padding: 0
            }}
          >
            💖 Support Loreweaver
          </button>
          {' • '}
          <a
            href="mailto:contact@lore-weaver.app"
            style={{ color: 'var(--text-accent)', textDecoration: 'underline' }}
          >
            Contact
          </a>
          {' • '}
          <a
            href="https://github.com/jowens-dev/Loreweaver"
            target="_blank"
            rel="noopener noreferrer"
            style={{ color: 'var(--text-accent)', textDecoration: 'underline' }}
          >
            Open Source on GitHub
          </a>
        </div>
        <div style={{ fontSize: '0.66rem', opacity: 0.6 }}>
          Unofficial Fan Content permitted under the <a href="https://company.wizards.com/fancontentpolicy" target="_blank" rel="noreferrer" style={{ color: 'var(--text-accent)', textDecoration: 'underline' }}>WotC Fan Content Policy</a>. © Wizards of the Coast LLC.
        </div>
      </footer>

      {/* Support Modal */}
      <SupportModal
        isOpen={isSupportModalOpen}
        onClose={() => setIsSupportModalOpen(false)}
      />
    </div>
  );
}

export default App;


