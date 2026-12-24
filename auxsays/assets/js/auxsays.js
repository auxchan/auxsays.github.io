document.addEventListener('DOMContentLoaded', () => {
  const motionQuery = window.matchMedia('(prefers-reduced-motion: reduce)');
  const finePointerQuery = window.matchMedia('(hover: hover) and (pointer: fine)');
  const desktopMotionQuery = window.matchMedia('(min-width: 900px)');
  const prefersReducedMotion = motionQuery.matches;
  const prefersFinePointer = finePointerQuery.matches;
  const allowAmbientMotion = !prefersReducedMotion && desktopMotionQuery.matches;

  // Systems lottie: keep the premium ambient layer, but avoid running it on touch/mobile
  // where it competes with scrolling. Particles have been removed sitewide.
  if (window.lottie && allowAmbientMotion) {
    const lottieNode = document.getElementById('systems-lottie');
    if (lottieNode && !lottieNode.dataset.loaded) {
      const path = `${window.location.origin}/assets/lottie/systems-pulse.json`;
      try {
        const animation = window.lottie.loadAnimation({
          container: lottieNode,
          renderer: 'svg',
          loop: true,
          autoplay: true,
          path,
        });
        lottieNode.dataset.loaded = 'true';
        document.addEventListener('visibilitychange', () => {
          if (document.hidden) animation.pause();
          else animation.play();
        });
      } catch (e) {}
    }
  }

  // REVEALS -- opt-in, armed in the <head> before first paint, revealed here.
  //
  // The CSS default is VISIBLE and `html.js-reveal` arms the hidden start state. The arming moved
  // to a synchronous script in aux-base.html's <head>, where it lands before the browser paints;
  // doing it from this deferred script meant content painted visible and then faded OUT, measured
  // at 1.5s to opacity 0 on the live /updates/adobe/ page. The capability and reduced-motion
  // checks live there with the arming, because the decision and its consequence belong together.
  //
  // threshold 0 replaces 0.08: intersectionRatio for an element taller than the viewport is
  // (viewportHeight / elementHeight), so 0.08 was unsatisfiable above ~12 viewports and the
  // 410-row Adobe history never revealed. 0 fires as soon as any part of the element enters.
  const reveals = document.querySelectorAll('.reveal-up');
  const root = document.documentElement;
  // The inline head script already decided whether to arm, and did it BEFORE first paint -- doing
  // it here instead cost a measured 1.5s fade-out-and-back on every page. This script's job is to
  // honour that decision, not to retake it: it claims the reveals so the head script's failsafe
  // stands down, then reveals them. If the head script chose not to arm (no observer, reduced
  // motion) there is nothing to reveal, because the CSS default is already visible.
  window.__auxRevealReady = true;
  if (root.classList.contains('js-reveal') && reveals.length) {
    const io = new IntersectionObserver((entries) => {
      entries.forEach((entry) => {
        if (entry.isIntersecting) {
          entry.target.classList.add('is-visible');
          io.unobserve(entry.target);
        }
      });
    }, { threshold: 0, rootMargin: '0px 0px -4% 0px' });
    reveals.forEach((el) => io.observe(el));
    // Belt and braces: anything still unrevealed shortly after load is shown regardless, so a
    // missed callback can never leave content hidden.
    window.setTimeout(() => {
      document.querySelectorAll('.reveal-up:not(.is-visible)').forEach((el) => {
        const r = el.getBoundingClientRect();
        if (r.top < window.innerHeight && r.bottom > 0) el.classList.add('is-visible');
      });
    }, 1200);
  }

  // homepage coverage cards
  const coverageCards = Array.from(document.querySelectorAll('[data-card]'));
  const prefersTouch = !prefersFinePointer || window.innerWidth < 900;
  function setCardState(card, open) {
    if (!card) return;
    card.classList.toggle('is-open', open);
    const hit = card.querySelector('.coverage-hit');
    if (hit) hit.setAttribute('aria-expanded', open ? 'true' : 'false');
  }
  function closeOthers(activeCard) {
    coverageCards.forEach((card) => {
      if (card !== activeCard) setCardState(card, false);
    });
  }
  coverageCards.forEach((card) => {
    const hit = card.querySelector('.coverage-hit');
    if (!hit) return;
    if (!prefersTouch) {
      card.addEventListener('mouseenter', () => {
        closeOthers(card);
        setCardState(card, true);
      });
      card.addEventListener('mouseleave', () => {
        setCardState(card, false);
      });
    }
    hit.addEventListener('click', () => {
      const willOpen = !card.classList.contains('is-open');
      closeOthers(card);
      setCardState(card, willOpen);
    });
  });
  if (prefersTouch && coverageCards.length) setCardState(coverageCards[0], true);

  const rafDebounce = (fn) => {
    let frame = 0;
    return (...args) => {
      if (frame) cancelAnimationFrame(frame);
      frame = requestAnimationFrame(() => {
        frame = 0;
        fn(...args);
      });
    };
  };

  // article search filter
  const search = document.getElementById('article-search');
  const chips = document.querySelectorAll('.chip');
  const articleCards = Array.from(document.querySelectorAll('.article-card'));
  let activeFilter = 'all';
  const applyArticleFilters = () => {
    const query = (search?.value || '').toLowerCase().trim();
    articleCards.forEach((card) => {
      const haystack = [card.dataset.title || '', card.dataset.description || '', card.dataset.tags || ''].join(' ').toLowerCase();
      const categories = (card.dataset.categories || '').toLowerCase();
      const categoryMatch = activeFilter === 'all' || categories.includes(activeFilter);
      const queryMatch = !query || haystack.includes(query);
      card.hidden = !(categoryMatch && queryMatch);
    });
  };
  const scheduleArticleFilters = rafDebounce(applyArticleFilters);
  chips.forEach((chip) => {
    chip.addEventListener('click', () => {
      chips.forEach((c) => c.classList.remove('is-active'));
      chip.classList.add('is-active');
      activeFilter = chip.dataset.filter;
      scheduleArticleFilters();
    });
  });
  search?.addEventListener('input', scheduleArticleFilters, { passive: true });

  // My Patch Watchlist: the visitor's own product list, local to this browser.
  //
  // Local-first by design -- no account, no backend, no API. The only thing stored is a list of
  // canonical product ids, which is the identity the whole site already keys on, so a watch made
  // on a patch page is the same watch the feed filters by. Nothing here is personal information
  // and nothing leaves the browser.
  const WATCHLIST_KEY = 'auxsays.patchWatchlist.v1';
  // Product ids are slugs (`obs-studio`, `microsoft-windows-11`). Anything else in storage was not
  // written by this feature, so it is ignored rather than trusted.
  const PRODUCT_ID_RE = /^[a-z0-9][a-z0-9-]{0,63}$/;

  const readWatchlist = () => {
    // Storage can be unavailable (private mode, blocked cookies, embedded webview) and its contents
    // can be anything a previous version or another tab wrote. Every failure degrades to "nothing
    // watched" rather than throwing, because a broken list must never break the page around it.
    let raw = null;
    try {
      raw = window.localStorage.getItem(WATCHLIST_KEY);
    } catch (error) {
      return new Set();
    }
    if (!raw) return new Set();
    let parsed = null;
    try {
      parsed = JSON.parse(raw);
    } catch (error) {
      return new Set();
    }
    if (!Array.isArray(parsed)) return new Set();
    const clean = new Set();
    parsed.forEach((entry) => {
      // Strings only. Coercing first would let `[1,2,3]` through, because "1" is slug-shaped --
      // and a number in this list is malformed data, never a product id.
      if (typeof entry !== 'string') return;
      const id = entry.trim().toLowerCase();
      if (PRODUCT_ID_RE.test(id)) clean.add(id);
    });
    return clean;
  };

  const writeWatchlist = (ids) => {
    try {
      window.localStorage.setItem(WATCHLIST_KEY, JSON.stringify(Array.from(ids).sort()));
      return true;
    } catch (error) {
      // Fail soft: the in-memory state still drives this page, it just will not survive a reload.
      return false;
    }
  };

  const watchlistCount = () => readWatchlist().size;
  const isWatched = (productId) => readWatchlist().has(String(productId || '').trim().toLowerCase());

  const setWatched = (productId, watched) => {
    const id = String(productId || '').trim().toLowerCase();
    if (!PRODUCT_ID_RE.test(id)) return false;
    const ids = readWatchlist();
    // A Set makes a repeated watch a no-op, so the same product cannot appear twice in storage.
    if (watched) ids.add(id); else ids.delete(id);
    writeWatchlist(ids);
    return watched;
  };

  const watchToggles = () => Array.from(document.querySelectorAll('[data-watch-product]'));

  // PAINTING AND BROADCASTING ARE SEPARATE, and they have to be. A listener that repaints in
  // response to the change event must not re-broadcast it: the dispatch below is synchronous, so a
  // listener calling the broadcasting version re-enters itself until the stack overflows. The
  // dashboard re-renders its cards on every change and paints the new buttons, so it calls this.
  const paintWatchControls = () => {
    const ids = readWatchlist();
    watchToggles().forEach((button) => {
      const id = String(button.dataset.watchProduct || '').trim().toLowerCase();
      const name = button.dataset.watchLabel || 'this product';
      const watched = ids.has(id);
      button.setAttribute('aria-pressed', watched ? 'true' : 'false');
      button.classList.toggle('is-watching', watched);
      // The accessible name carries the product, so a screen reader hears which product it is
      // rather than ten identical "Watch product" buttons.
      button.setAttribute('aria-label', watched ? `Watching ${name}. Select to stop watching.` : `Watch ${name}`);
      const text = button.querySelector('[data-watch-text]');
      if (text) text.textContent = watched ? (button.dataset.watchTextOn || 'Watching') : (button.dataset.watchTextOff || 'Watch product');
    });
    document.querySelectorAll('[data-watchlist-count]').forEach((node) => {
      node.textContent = String(ids.size);
    });
  };

  // `source` is the control the reader activated, when there is one (a storage event from another
  // tab has none), and `sourceTop` where it sat on screen at that moment, measured before anything
  // repainted. Listeners that redraw around it -- My Patch Stack keeps that control where it was --
  // read them from the event; nothing else does.
  const syncWatchControls = (source, sourceTop) => {
    paintWatchControls();
    document.dispatchEvent(new CustomEvent('auxsays:watchlist-change', {
      detail: {
        size: readWatchlist().size,
        source: source || null,
        sourceTop: typeof sourceTop === 'number' ? sourceTop : null,
      },
    }));
  };

  document.addEventListener('click', (event) => {
    const button = event.target.closest('[data-watch-product]');
    if (!button) return;
    // Several of these sit inside cards that are themselves links; watching must not navigate.
    event.preventDefault();
    event.stopPropagation();
    const id = button.dataset.watchProduct;
    // Measured BEFORE the repaint: repainting relabels other controls ("Watching" -> "Watch
    // product" on a card above), which can move this one before any listener could measure it.
    const top = button.getBoundingClientRect().top;
    setWatched(id, !isWatched(id));
    syncWatchControls(button, top);
  });

  // Another tab changed the list: reflect it here rather than showing two different truths.
  window.addEventListener('storage', (event) => {
    if (event.key === WATCHLIST_KEY) syncWatchControls();
  });

  if (watchToggles().length || document.querySelector('[data-watchlist-count]')) syncWatchControls();

  // Homepage: surface the visitor's products inside Patch Signals without becoming a second feed.
  // Watched signals are marked and moved to the front; nothing is removed, so a first-time visitor
  // with no local state sees exactly what they saw before, and everyone still discovers the major
  // updates outside their own list.
  const homeSignalList = document.querySelector('[data-home-signal-list]');
  if (homeSignalList) {
    const applyHomeWatchlist = () => {
      const ids = readWatchlist();
      const items = Array.from(homeSignalList.querySelectorAll('[data-home-patch-signal]'));
      const watched = [];
      items.forEach((item) => {
        const hit = ids.has(String(item.dataset.productId || '').trim().toLowerCase());
        item.classList.toggle('is-watched', hit);
        const flag = item.querySelector('[data-home-watch-flag]');
        if (flag) flag.hidden = !hit;
        if (hit) watched.push(item);
      });
      // Move watched items to the front, preserving their order relative to each other.
      watched.reverse().forEach((item) => homeSignalList.prepend(item));
      const note = document.querySelector('[data-home-watchlist-note]');
      if (note) note.hidden = watched.length === 0;
    };
    applyHomeWatchlist();
    document.addEventListener('auxsays:watchlist-change', applyHomeWatchlist);
  }

  // My Installed Versions: which tracked build the reader is actually running.
  //
  // The reader never types a version. They pick a record AUXSAYS already tracks, so what is stored
  // is a real patch identity -- product, version, and the build where the product has one -- and
  // never a guess a semantic-version parser made. That is why there is no parser here.
  const INSTALLED_KEY = 'auxsays.installedVersions.v1';

  const readInstalled = () => {
    // Same fail-soft contract as the watchlist: storage can be unavailable and its contents can be
    // anything. A broken entry is dropped, never thrown, because Patch Stack must still render.
    let raw = null;
    try {
      raw = window.localStorage.getItem(INSTALLED_KEY);
    } catch (error) {
      return {};
    }
    if (!raw) return {};
    let parsed = null;
    try {
      parsed = JSON.parse(raw);
    } catch (error) {
      return {};
    }
    if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) return {};
    const clean = {};
    Object.keys(parsed).forEach((key) => {
      const id = String(key || '').trim().toLowerCase();
      const entry = parsed[key];
      if (!PRODUCT_ID_RE.test(id) || !entry || typeof entry !== 'object') return;
      const version = String(entry.v == null ? '' : entry.v).trim();
      const url = String(entry.u == null ? '' : entry.u).trim();
      if (!version) return;
      clean[id] = {
        v: version,
        b: String(entry.b == null ? '' : entry.b).trim(),
        d: String(entry.d == null ? '' : entry.d).trim(),
        u: url.startsWith('/') && !url.startsWith('//') ? url : '',
      };
    });
    return clean;
  };

  const writeInstalled = (map) => {
    try {
      window.localStorage.setItem(INSTALLED_KEY, JSON.stringify(map));
      return true;
    } catch (error) {
      return false;
    }
  };

  const setInstalled = (productId, entry) => {
    const id = String(productId || '').trim().toLowerCase();
    if (!PRODUCT_ID_RE.test(id)) return false;
    const map = readInstalled();
    if (entry === null) delete map[id];
    else map[id] = entry;
    writeInstalled(map);
    document.dispatchEvent(new CustomEvent('auxsays:installed-change', { detail: { id } }));
    return true;
  };

  // The version string carries the only channel signal this repo actually has: three records in
  // 1,200 set a channel label, so a channel taxonomy would have to be invented, and inventing one
  // is explicitly not this feature's job. `beta` is therefore computed at build time from the same
  // textual signal the published verdict already uses, and is consumed here, not re-derived.
  // How many releases an upgrade path shows before it starts counting the rest.
  const PATH_LIMIT = 10;

  // PARALLEL SERVICING LINES, read off the record data. No version parsing, no arithmetic: only
  // equality between `update_version` strings and the order the records already have.
  //
  // Windows ships 26H1, 25H2, 24H2 and 23H2 side by side, so "newer by date" is not "later in a
  // sequence" there. PowerPoint is also build-aware but its versions run one after another, so it
  // IS a sequence. Build-awareness alone therefore cannot tell them apart, and grouping every
  // build-aware product by version would shatter PowerPoint's real chronology into 17 singletons.
  //
  // What separates them is structural: a line that STOPS and RESTARTS further down a date-ordered
  // window was running beside another one the whole time. Measured over the shipped payload, that
  // fires for Windows (4 versions in non-contiguous blocks) and for nothing else -- PowerPoint's
  // 17 versions are 17 contiguous blocks.
  const parallelLines = (recs) => {
    const blocks = new Map();
    let prev = null;
    recs.forEach((rec) => {
      const version = rec[0];
      if (version !== prev) blocks.set(version, (blocks.get(version) || 0) + 1);
      prev = version;
    });
    let interleaved = false;
    blocks.forEach((count) => { if (count > 1) interleaved = true; });
    if (interleaved) return true;
    // Interleaving needs a line to appear twice. Two lines that each appear once in the window are
    // still parallel if they shipped on the same DAY -- but that signal only means anything where
    // the version names a LINE. Every non-build-aware product here has a distinct version per
    // record, so co-publication there is just two releases in one day, which GitHub does 18 times.
    if (!recs.some((rec) => String(rec[1] || '') !== '')) return false;
    const byDate = new Map();
    let coPublished = false;
    recs.forEach((rec) => {
      const date = String(rec[2] || '');
      if (!date) return;
      if (!byDate.has(date)) byDate.set(date, rec[0]);
      else if (byDate.get(date) !== rec[0]) coPublished = true;
    });
    return coPublished;
  };

  // Render-ready chronology: oldest first, with every adjacency the record data CANNOT order
  // flagged rather than quietly presented as a step. `startDate` is the reader's own release, so
  // the flag also covers the first step -- the collision that actually happens, because a reader
  // can sit in a tied-date group with the record right above them.
  const asSequence = (records, startDate) => {
    let prevDate = String(startDate || '');
    return records.slice().reverse().map((rec) => {
      const date = String(rec[2] || '');
      const tied = !!(prevDate && date && date === prevDate);
      prevDate = date;
      return { rec: rec, tied: tied };
    });
  };

  // The set of releases newer than the reader, presented in the only shape the data supports.
  const newerView = (newerRecs, allRecs, startDate, truncatedStart) => {
    const hidden = Math.max(0, newerRecs.length - PATH_LIMIT);
    const shown = newerRecs.slice(0, PATH_LIMIT);
    if (parallelLines(allRecs)) {
      // Grouped by line, with NO endpoint. `recs[0]` is the newest record by date, which on a
      // parallel product can sit on an OLDER line than the reader's -- naming it as the end of a
      // path would draw an arrow pointing backwards, underneath a sentence saying no clear update
      // exists. Each group is internally ordered, which is safe: inside one line every record in
      // the corpus has a distinct date.
      const order = [];
      const groups = new Map();
      shown.forEach((rec) => {
        if (!groups.has(rec[0])) { groups.set(rec[0], []); order.push(rec[0]); }
        groups.get(rec[0]).push(rec);
      });
      return {
        pathKind: 'newer',
        parallel: true,
        lines: order.map((version) => ({ version: version, steps: asSequence(groups.get(version), '') })),
        path: [],
        hidden: hidden,
        truncatedStart: !!truncatedStart,
      };
    }
    return {
      pathKind: 'newer',
      parallel: false,
      lines: [],
      path: asSequence(shown, startDate),
      hidden: hidden,
      truncatedStart: !!truncatedStart,
    };
  };

  // -1 / 0 / 1 for purely dotted-numeric versions ("3.2.10" > "2.0.9"), or null when either is not.
  // Used ONLY by platformScopedState, and only ever to WITHHOLD a confident claim: chronology still
  // comes from dates (see SD-K), and version magnitude can turn an UPDATE AVAILABLE or a CURRENT into
  // PLATFORM APPLICABILITY UNKNOWN, never the reverse.
  const versionOrder = (a, b) => {
    const parse = (v) => {
      const text = String(v || '').trim();
      return /^\d+(\.\d+)*$/.test(text) ? text.split('.').map(Number) : null;
    };
    const x = parse(a);
    const y = parse(b);
    if (!x || !y) return null;
    for (let i = 0; i < Math.max(x.length, y.length); i += 1) {
      const d = (x[i] || 0) - (y[i] || 0);
      if (d) return d > 0 ? 1 : -1;
    }
    return 0;
  };

  // PRODUCTS THAT PUBLISH RELEASE NOTES PER PLATFORM (AUX-050). Elgato documents some versions in
  // separate Windows and macOS articles, so date order across them is not an upgrade order: a reader
  // on Wave Link 3.2.10 (Windows notes) was told UPDATE AVAILABLE to 2.0.9 (macOS notes, an older
  // version published a week later), and a 2.0.9 reader CURRENT. rec[11] says whose notes a record
  // holds: 'windows' / 'macos' (the article title says so) or 'windows_macos' (its installers for this
  // exact version cover both). ABSENT means the scope is unknown, never "every platform".
  //   * A release APPLIES to the reader when it carries the reader's own value, or covers both
  //     platforms for a single-platform reader. A both-platforms reader is compared only with other
  //     both-platforms releases: a Windows-only release does not supersede notes for both.
  //   * UPDATE AVAILABLE needs a same-platform release that is strictly later (no same-day tie),
  //     strictly greater by version, and stable for a stable reader.
  //   * CURRENT needs nothing later on the platform AND nothing elsewhere (another or unknown
  //     platform) that is later-dated or a higher or unorderable version.
  //   * Everything else is PLATFORM APPLICABILITY UNKNOWN: no target, no path.
  // Which products: ONLY the site-owned flag (`official_notes_by_platform`). It engages before any
  // record is labelled, and a label appearing on an unflagged product changes nothing here.
  const platformScopedState = (entry, recs, index) => {
    const platformOf = (r) => String((r && r[11]) || '');
    const dateOf = (r) => String((r && r[2]) || '');
    const mine = recs[index];
    const unknown = { state: 'PLATFORM APPLICABILITY UNKNOWN', latest: null, mine, latestScope: '',
                      pathKind: '' };
    const myPlatform = platformOf(mine);
    if (!myPlatform) return unknown;
    const myDate = String(entry.d || mine[2] || '');
    const others = recs.filter((r, i) => i !== index);
    const applies = (r) => platformOf(r) === myPlatform
      || (myPlatform !== 'windows_macos' && platformOf(r) === 'windows_macos');
    const applicable = others.filter(applies);
    const elsewhereNews = others.filter((r) => !applies(r)
      && (dateOf(r) > myDate || versionOrder(r[0], mine[0]) !== -1));
    // An EARLIER same-platform release that is not a LOWER version contradicts the order (or cannot
    // be checked against it), so neither CURRENT nor an update can be claimed.
    if (applicable.some((r) => dateOf(r) < myDate && versionOrder(r[0], mine[0]) !== -1)) {
      return unknown;
    }
    const later = applicable.filter((r) => dateOf(r) > myDate);
    if (!later.length) {
      // A same-day sibling on the reader's platform leaves the order unrecorded -- but only when
      // nothing is strictly later, as on every other product: a real later update still wins.
      if (myDate && applicable.some((r) => dateOf(r) === myDate)) {
        return { state: 'RELEASE ORDER NOT RECORDED', latest: null, mine, latestScope: '', pathKind: '' };
      }
      return elsewhereNews.length ? unknown
        : { state: 'CURRENT', latest: mine, mine, latestScope: 'platform', scopePlatform: myPlatform,
            pathKind: '' };
    }
    // A later same-platform release that is not a GREATER version contradicts the order.
    if (later.some((r) => versionOrder(r[0], mine[0]) !== 1)) return unknown;
    const stable = later.filter((r) => !r[4]);
    if (mine[4] || !stable.length) {
      return { state: 'NEWER TRACKED VERSION EXISTS', latest: later[0], mine, latestScope: 'platform',
               scopePlatform: myPlatform, pathKind: '' };
    }
    return {
      state: 'UPDATE AVAILABLE',
      latest: stable[0],
      mine,
      latestScope: 'platform',
      scopePlatform: myPlatform,
      pathKind: 'upgrade',
      parallel: false,
      lines: [],
      path: asSequence(stable.slice(0, PATH_LIMIT), entry.d),
      hidden: Math.max(0, stable.length - PATH_LIMIT),
      truncatedStart: false,
      omittedBetas: later.length - stable.length,
    };
  };

  // PARALLEL RELEASE TRACKS (G93). Adobe services Acrobat and Acrobat Reader on two tracks at the
  // same time, Continuous (26.003.22110) and Classic (20.005.30838); rec[13] carries the record's
  // `target_track`. A Continuous release is not an update to a Classic installation, so for these
  // products UPDATE AVAILABLE needs a newer stable release on the SAME non-empty track. A Classic
  // reader with no newer Classic release gets no target, and a track missing on either side names
  // nothing. Only these products, by id: no other product's comparison changes. The Python port
  // (lib/evidence_overview.TRACK_SCOPED_PRODUCTS) holds the same list; test_acrobat_track_scope pins
  // the two equal and runs one fixture set through both.
  const TRACK_SCOPED_PRODUCTS = new Set(['adobe-acrobat-pro', 'adobe-acrobat-reader']);

  const installedState = (entry, product) => {
    const recs = Array.isArray(product && product.recs) ? product.recs : [];
    if (!entry) return { state: '' };
    // rec shape: [version, build, date, url, beta, ..., notes platform (11), scope (12), track (13)]
    // Nothing tracked means nothing to compare against. Reporting "newer releases exist" here
    // would be an assertion about records that do not exist.
    if (!recs.length) return { state: '' };
    const sameIdentity = (r) => r[0] === entry.v && String(r[1] || '') === String(entry.b || '');
    const index = recs.findIndex(sameIdentity);
    const platformSplit = !!(product && product.split);
    if (platformSplit && index >= 0) return platformScopedState(entry, recs, index);

    if (index < 0) {
      // Absent from the tracked list. Only call that "no longer tracked" when it SHOULD have been
      // in the window we published: anything older than the window is simply older, and saying it
      // vanished would be a confident wrong answer.
      const oldest = recs.length ? String(recs[recs.length - 1][2] || '') : '';
      // STRICTLY newer than the oldest record published. An EQUAL date means a sibling record
      // straddles the window boundary and is still tracked; calling it vanished was a
      // confident wrong answer about a page the reader had just claimed.
      if (entry.d && oldest && entry.d > oldest) {
        // The reader's release should have been in this window and is not. There is no position to
        // measure anything from, so there is no chronology to show -- only the fact itself.
        return { state: 'INSTALLED VERSION NO LONGER TRACKED', pathKind: '' };
      }
      // Older than everything published here. Every listed record is newer than the reader, but
      // releases between theirs and this window exist and are not listed, so the run is marked
      // truncated rather than presented as complete. On a platform-split product the reader's own
      // platform is not even known here, so no record can be offered as theirs.
      if (platformSplit) {
        return { state: 'PLATFORM APPLICABILITY UNKNOWN', latest: null, mine: null, latestScope: '',
                 pathKind: '' };
      }
      return Object.assign(
        { state: 'NEWER TRACKED VERSION EXISTS', latest: recs[0], mine: null },
        newerView(recs, recs, '', true)
      );
    }
    // CHRONOLOGY COMES FROM DATES, NEVER FROM ARRAY POSITION. `recs` is sorted by publish date
    // descending, so a tie is broken by whatever order the pages happened to be in -- a sort
    // accident, not a release sequence. Windows 26H2 published 26300.9457 and 26300.9550 both on
    // 2026-09-29, and slicing at `index` turned that accident into advice: whichever sibling sorted
    // first became "a newer stable release" for a reader on the other, and swapping the two records
    // swapped the advice. A release AUXSAYS cannot place after yours is never a step.
    const myDate = String(entry.d || recs[index][2] || '');
    const dateOf = (r) => String((r && r[2]) || '');
    const buildAware = recs.some((r) => String(r[1] || '') !== '');
    // Scoped to the reader's OWN servicing line. A same-day release on a DIFFERENT Windows line is
    // a parallel sibling and was never a step either; that is already handled further down by
    // `sameTrain`, and nothing here changes it.
    const onMyLine = (r) => !buildAware || r[0] === entry.v;
    const tiedOnMyLine = !myDate ? [] : recs.filter((r, i) =>
      i !== index && dateOf(r) === myDate && onMyLine(r));
    const isTied = (r) => tiedOnMyLine.indexOf(r) >= 0;

    // Same-day siblings shown as what they are: a set with no recorded order. `asSequence` flags
    // every one of them tied against the reader's own date, so the existing run notice opens once
    // and the connector breaks at the boundary instead of drawing a step.
    const tiedView = (siblings) => ({
      pathKind: 'tied',
      parallel: false,
      lines: [],
      path: asSequence(siblings.slice(0, PATH_LIMIT), myDate),
      hidden: Math.max(0, siblings.length - PATH_LIMIT),
      truncatedStart: false,
      omittedBetas: 0,
    });

    const newer = recs.slice(0, index).filter((r) => !isTied(r));
    if (!newer.length) {
      // Nothing above the reader that the data can place after them. A same-day sibling on their
      // line leaves them neither demonstrably current nor demonstrably behind -- and every other
      // state has to claim one of those, so each would print a sentence the records do not support.
      if (tiedOnMyLine.length) {
        return Object.assign(
          { state: 'RELEASE ORDER NOT RECORDED', latest: null, mine: recs[index], latestScope: '' },
          tiedView(tiedOnMyLine)
        );
      }
      return { state: 'CURRENT', latest: recs[0], mine: recs[index], pathKind: '' };
    }

    const installedIsBeta = !!recs[index][4];
    // "Never point a stable reader AT a beta" is satisfied by choosing a stable target, not by
    // refusing to speak because a beta sits in between. Vetoing on any newer beta made the states
    // non-monotonic: DaVinci 20.3.3 read UPDATE AVAILABLE while 20.3.2, further behind, did not.
    const newerStable = newer.filter((r) => !r[4]);
    if (installedIsBeta || !newerStable.length) {
      return Object.assign(
        { state: 'NEWER TRACKED VERSION EXISTS', latest: recs[0], mine: recs[index] },
        newerView(newer, recs, entry.d, false)
      );
    }
    // Build-aware products run parallel trains: 26H1 is not "an update" to 25H2, it is a different
    // servicing line. Only a newer build of the SAME version is an unambiguous update.
    const sameTrain = newerStable.filter((r) => r[0] === entry.v);
    if (buildAware && !sameTrain.length) {
      return Object.assign(
        { state: 'NEWER TRACKED VERSION EXISTS', latest: recs[0], mine: recs[index] },
        newerView(newer, recs, entry.d, false)
      );
    }
    // The state was train-aware but the record displayed next to it was not, so 16 of 24 Windows
    // builds named another servicing train under the one sentence promising the same one.
    //
    // The applicable run is the SAME list the target is drawn from, so the path cannot end anywhere
    // other than the release this state already named. Betas are not steps on it; they are counted
    // so the panel can say so instead of silently dropping them.
    // On a track-scoped product only the reader's own track is a run at all: a newer release on the
    // other track is newer, but it is not an update to theirs (G93).
    const trackScoped = TRACK_SCOPED_PRODUCTS.has(String((product && product.id) || '').trim().toLowerCase());
    const myTrack = String(recs[index][13] || '').trim();
    const onMyTrack = (r) => !trackScoped || (myTrack !== '' && String(r[13] || '').trim() === myTrack);
    const applicable = (buildAware ? sameTrain : newerStable).filter(onMyTrack);
    if (!applicable.length) {
      return Object.assign(
        { state: 'NEWER TRACKED VERSION EXISTS', latest: recs[0], mine: recs[index] },
        newerView(newer, recs, entry.d, false)
      );
    }
    const hidden = Math.max(0, applicable.length - PATH_LIMIT);
    return {
      state: 'UPDATE AVAILABLE',
      latest: applicable[0] || recs[0],
      // The reader's OWN record, so the panel can open on it with the same per-release data every
      // other row carries instead of re-deriving identity from the stored entry.
      mine: recs[index],
      // Only a train-scoped target needs the narrower label: it is the newest on the reader's line,
      // not the newest tracked, and on Windows those are different records. A track-scoped target
      // needs it only when a release is dated after it (a Classic reader while Continuous moves on);
      // the newest release of all keeps the plain label.
      latestScope: (buildAware || (trackScoped && recs.some((r) => dateOf(r) > dateOf(applicable[0]))))
        ? 'line' : '',
      pathKind: 'upgrade',
      parallel: false,
      lines: [],
      path: asSequence(applicable.slice(0, PATH_LIMIT), entry.d),
      hidden: hidden,
      truncatedStart: false,
      omittedBetas: newer.length - newerStable.length,
    };
  };

  const paintInstalledControls = () => {
    const map = readInstalled();
    document.querySelectorAll('[data-iv-here]').forEach((button) => {
      const id = String(button.dataset.ivHere || '').trim().toLowerCase();
      const entry = map[id];
      const isThis = !!entry && entry.v === (button.dataset.ivV || '')
        && String(entry.b || '') === String(button.dataset.ivB || '');
      button.setAttribute('aria-pressed', isThis ? 'true' : 'false');
      button.classList.toggle('is-installed', isThis);
      const text = button.querySelector('[data-iv-here-text]');
      if (text) text.textContent = isThis ? 'This is your version' : 'I am on this version';
      // Visible words FIRST, so voice control matches what the reader can actually see.
      button.setAttribute('aria-label', isThis
        ? 'This is your version. Select to clear it.'
        : 'I am on this version. Save this release as your installed version.');
    });
    // Product history: mark the row the reader saved. Subtle, and added by the client so the
    // history table itself stays what it was.
    document.querySelectorAll('tr[data-record-url]').forEach((row) => {
      const id = String(row.dataset.recordProduct || '').trim().toLowerCase();
      const entry = map[id];
      const mine = !!entry && entry.u && entry.u === row.dataset.recordUrl;
      row.classList.toggle('is-your-version', mine);
      let marker = row.querySelector('[data-iv-marker]');
      if (mine && !marker) {
        const cell = row.querySelector('.patch-cell-version');
        if (cell) {
          marker = document.createElement('span');
          marker.className = 'patch-iv-yours';
          marker.setAttribute('data-iv-marker', '');
          marker.textContent = 'Your version';
          cell.appendChild(marker);
        }
      } else if (!mine && marker) {
        marker.remove();
      }
    });
  };

  document.addEventListener('click', (event) => {
    const here = event.target.closest('[data-iv-here]');
    if (!here) return;
    event.preventDefault();
    const id = here.dataset.ivHere;
    const already = here.getAttribute('aria-pressed') === 'true';
    setInstalled(id, already ? null : {
      v: here.dataset.ivV || '',
      b: here.dataset.ivB || '',
      d: here.dataset.ivD || '',
      u: here.dataset.ivU || '',
    });
  });

  document.addEventListener('auxsays:installed-change', paintInstalledControls);
  window.addEventListener('storage', (event) => {
    // Broadcast rather than paint. This painter only touches the patch-page button and history
    // rows, neither of which exists on the dashboard -- so painting alone left a second tab
    // reading "Current version not set" over storage that had one. A dispatch writes nothing, so
    // there is no loop.
    if (event.key === INSTALLED_KEY) {
      document.dispatchEvent(new CustomEvent('auxsays:installed-change', { detail: { id: '' } }));
    }
  });
  if (document.querySelector('[data-iv-here], tr[data-record-url]')) paintInstalledControls();

  // My Patch Stack: a dashboard over the SAME watchlist, rendered from a payload Jekyll built.
  //
  // It lives in this closure deliberately, so it reuses `readWatchlist`/`setWatched` rather than
  // re-implementing the id validation and fail-soft storage rules a second time. Unwatch buttons
  // carry `data-watch-product`, so the delegated handler above already drives them and the page
  // re-renders off the same `auxsays:watchlist-change` event every other surface listens to.
  const stackNode = document.getElementById('patch-stack-data');
  if (stackNode) {
    let catalogue = [];
    try {
      const parsed = JSON.parse(stackNode.textContent || '[]');
      if (Array.isArray(parsed)) catalogue = parsed;
    } catch (error) {
      catalogue = [];
    }
    const byId = new Map(catalogue.filter((p) => p && p.id).map((p) => [String(p.id).toLowerCase(), p]));

    const strip = document.querySelector('[data-stack-strip]');
    const emptyPanel = document.querySelector('[data-stack-empty]');
    const body = document.querySelector('[data-stack-body]');
    const attentionGrid = document.querySelector('[data-stack-attention-grid]');
    const attentionNone = document.querySelector('[data-stack-attention-none]');
    const allGrid = document.querySelector('[data-stack-all-grid]');
    const chooserTags = document.querySelector('[data-stack-chooser-tags]');
    const addTags = document.querySelector('[data-stack-add-tags]');

    // An elevated signal is something the record ALREADY says. Nothing here invents a verdict or
    // promotes negative sentiment into one: rank 0-2 is AVOID / WAIT / TEST FIRST as the shared
    // verdict order defines them, and the official counts are the vendor's own.
    //
    // MONITORING DEGRADED is deliberately NOT an attention trigger. It is the ordinary state for
    // most records, so including it would put almost every product in a section whose only job is
    // to be short. Collection that has stopped or is blocked does qualify.
    const attentionOf = (entry) => {
      if (!entry || !entry.href) return '';
      if (entry.rank === 0 || entry.rank === 1 || entry.rank === 2) return scopedVerdict(entry.verdict, entry.scope);
      if ((entry.oa || 0) > 0) return `${entry.oa} active vendor issue${entry.oa === 1 ? '' : 's'}`;
      if ((entry.os || 0) > 0) return `${entry.os} safeguard hold${entry.os === 1 ? '' : 's'}`;
      if (entry.mon === 'COLLECTION BLOCKED') return 'Collection blocked';
      if (entry.mon === 'COLLECTION STALE') return 'Collection stale';
      return '';
    };

    const esc = (value) => String(value == null ? '' : value)
      .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');

    // A verdict and its scope are one statement ("WAIT if you use macOS 27.2"): printing the word
    // alone tells every reader what the page tells only one setup (GROWTH-3 review 1, D1).
    const scopedVerdict = (verdict, scope) => {
      const word = String(verdict == null ? '' : verdict);
      const where = String(scope == null ? '' : scope).trim();
      return where ? `${word} ${where}` : word;
    };
    const verdictHtml = (verdict, scope, rank) => {
      const where = String(scope == null ? '' : scope).trim();
      return `<span class="patch-verdict patch-verdict--rank${Number(rank)}">${esc(verdict)}</span>`
        + (where ? ` <span class="patch-verdict-scope">${esc(where)}</span>` : '');
    };

    // `esc` handles quoting, not schemes. Every href here is a site path, so anything that is not
    // one is dropped rather than rendered as a link.
    const safeHref = (value) => {
      const url = String(value == null ? '' : value).trim();
      return url.startsWith('/') && !url.startsWith('//') ? url : '';
    };

    // THE PRODUCT CHOOSER: every tracked product as a watch tag. ONE helper feeds both places it
    // appears -- the empty state and the "Watch more products" panel under a non-empty stack -- so
    // the two lists cannot drift. A product with no record yet is still watchable (the card has a
    // branch for it), so every product is listed, leading with the ones that have patches. The tags
    // carry `data-watch-product`, so the delegated watch handler toggles them and
    // paintWatchControls -- which every renderStack() call is followed by, synchronously, before
    // anything paints -- sets aria-pressed and the pressed look. The lists are drawn ONCE (see
    // renderStack) and only repainted after that, so a tag the reader is on is never replaced.
    const chooserHtml = (products) => (Array.isArray(products) ? products : [])
      .filter((p) => p && p.id)
      .sort((a, b) => (a.href ? 0 : 1) - (b.href ? 0 : 1)
        || String(a.name || '').localeCompare(String(b.name || '')))
      .map((p) => `<button type="button" class="patch-watch-tag" data-watch-product="${esc(p.id)}"`
        + ` data-watch-label="${esc(p.name)}" aria-pressed="false">`
        + `<span class="patch-watch-tag__mark" aria-hidden="true"></span>${esc(p.name)}</button>`)
      .join('');

    // SINCE YOUR LAST VISIT (R3-RET) -- BEGIN pure functions. scripts/tests/test_since_last_visit.py
    // runs this region as shipped under node, so nothing in it touches the DOM or storage.
    //
    // WHAT IS COMPARED: the payload this page was built with against a snapshot THIS BROWSER stored
    // the last time the reader opened the page -- per watched product, the identity (patch-page path),
    // verdict, scope and release date of each record the payload carried. Nothing is fetched or sent,
    // and AUXSAYS keeps no verdict history, so "was" is only ever what this page showed this browser.
    //
    // A VISIT, NOT A PAGE VIEW: the stored snapshot becomes the baseline once it is VISIT_GAP_MS old,
    // so a reload or a re-render inside one visit keeps showing the same changes instead of clearing
    // them the moment they are first seen.
    //
    // IDENTITY, NOT ORDER: a record is new when its path is absent from the baseline -- never because
    // of where it sits in an array. When the baseline's window was full (VISIT_RECS records, so older
    // ones existed beyond it), a record is new only if it is strictly newer than the oldest record the
    // baseline held: one that re-enters the bounded window from below (an archived sibling dropping
    // out, or two same-day records swapping places at the boundary) is not announced. Silence over a
    // false claim. When every record of the current window is new and older ones exist, the count is
    // a lower bound and is printed as "at least".
    const VISITS_KEY = 'auxsays.stackVisits.v1';
    const VISIT_GAP_MS = 30 * 60 * 1000;
    const VISIT_RECS = 24;
    const VISIT_PRODUCTS = 200;
    const SINCE_ROWS = 6;

    const visitText = (value, max) => (typeof value === 'string' ? value.slice(0, max) : '');

    // One stored snapshot {t, s}, or null. Anything malformed is dropped, never trusted or thrown.
    const cleanVisit = (value) => {
      if (!value || typeof value !== 'object' || Array.isArray(value)) return null;
      const t = Number(value.t);
      // A time outside the Date range (|t| > 8.64e15) would throw at toISOString: reject it here.
      if (!Number.isFinite(t) || t <= 0 || !Number.isFinite(new Date(t).getTime())) return null;
      const src = value.s;
      if (!src || typeof src !== 'object' || Array.isArray(src)) return null;
      const s = {};
      Object.keys(src).slice(0, VISIT_PRODUCTS).forEach((key) => {
        const id = String(key).toLowerCase();
        if (!PRODUCT_ID_RE.test(id) || !Array.isArray(src[key])) return;
        s[id] = src[key].slice(0, VISIT_RECS)
          .filter((row) => Array.isArray(row) && typeof row[0] === 'string'
            && row[0].startsWith('/') && !row[0].startsWith('//'))
          .map((row) => [visitText(row[0], 300), visitText(row[1], 60), visitText(row[2], 160), visitText(row[3], 10)]);
      });
      return { t, s };
    };

    const parseVisits = (raw) => {
      const none = { prev: null, cur: null };
      if (!raw || typeof raw !== 'string') return none;
      let parsed = null;
      try {
        parsed = JSON.parse(raw);
      } catch (error) {
        return none;
      }
      if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) return none;
      return { prev: cleanVisit(parsed.prev), cur: cleanVisit(parsed.cur) };
    };

    // The baseline for this visit: the last snapshot once it is a visit old, otherwise the baseline
    // this visit already chose. A clock that moved backwards also starts a new visit.
    const visitBaseline = (stored, now) => {
      const cur = stored && stored.cur;
      if (cur && Math.abs(now - cur.t) >= VISIT_GAP_MS) return cur;
      return (stored && stored.prev) || null;
    };

    const visitSnapshot = (products) => {
      const s = {};
      products.slice(0, VISIT_PRODUCTS).forEach((p) => {
        s[String(p.id).toLowerCase()] = (Array.isArray(p.recs) ? p.recs : []).slice(0, VISIT_RECS)
          .filter((r) => Array.isArray(r) && typeof r[3] === 'string')
          .map((r) => [r[3], String(r[5] == null ? '' : r[5]), String(r[12] == null ? '' : r[12]),
            String(r[2] == null ? '' : r[2])]);
      });
      return s;
    };

    // Per watched product the baseline knew: records new since then, and records whose verdict or
    // scope now differs from what this page showed then. A product the baseline did not know (watched
    // since) is skipped: every record of it would read as new, and none of that would be news.
    const sinceChanges = (baseline, products) => {
      const out = [];
      if (!baseline || !baseline.s) return out;
      products.forEach((p) => {
        const before = baseline.s[String(p.id).toLowerCase()];
        if (!Array.isArray(before)) return;
        const known = new Map(before.map((row) => [row[0], row]));
        const knownDates = before.map((row) => row[3]).filter(Boolean).sort();
        // A shorter window had nothing beyond it, so it has no floor.
        const floor = before.length >= VISIT_RECS && knownDates.length ? knownDates[0] : '';
        const added = [];
        const changed = [];
        let anyKnown = false;
        (Array.isArray(p.recs) ? p.recs : []).forEach((r) => {
          if (!Array.isArray(r) || typeof r[3] !== 'string') return;
          const was = known.get(r[3]);
          const verdict = String(r[5] == null ? '' : r[5]);
          const scope = String(r[12] == null ? '' : r[12]);
          if (!was) {
            if (!floor || String(r[2] == null ? '' : r[2]) > floor) added.push(r);
          } else {
            anyKnown = true;
            if (was[1] !== verdict || was[2] !== scope) changed.push({ rec: r, was: [was[1], was[2]] });
          }
        });
        // No record of this window was known and older ones exist beyond it: more may be new.
        const atLeast = added.length > 0 && !anyKnown && Number(p.more) > 0;
        if (added.length || changed.length) out.push({ product: p, added, changed, atLeast });
      });
      return out;
    };

    const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
    const visitDay = (t) => {
      const d = new Date(t);
      return `${MONTHS[d.getMonth()]} ${d.getDate()}, ${d.getFullYear()}`;
    };
    const releaseDay = (iso) => {
      const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(String(iso || ''));
      return m ? `${MONTHS[Number(m[2]) - 1]} ${Number(m[3])}, ${m[1]}` : '';
    };
    // The verdict exactly as the payload carries it (the gate's word and scope, as on its patch page).
    // A record with no verdict says so in the homepage's words rather than printing nothing.
    const sinceVerdict = (verdict, scope, rank) => (String(verdict == null ? '' : verdict)
      ? verdictHtml(verdict, scope, rank)
      : '<span class="patch-stack-since__none">no verdict yet</span>');
    const sinceLabel = (r) => esc(r[0]) + (r[1] ? ` <span class="patch-stack-since__build">build ${esc(r[1])}</span>` : '');

    const sinceHtml = (baseline, changes, products, feedAll) => {
      const parts = [];
      const iso = new Date(baseline.t).toISOString();
      parts.push(`<p class="patch-stack-since__when">Your last visit in this browser: <time datetime="${esc(iso)}">`
        + `${esc(visitDay(baseline.t))}</time>. Compared with what this page showed you then.</p>`);
      if (!changes.length) {
        parts.push('<p class="patch-stack-none" data-since-nothing>Nothing new for the products you watch since then:'
          + ' no new patch records and no verdict changes.</p>');
      } else {
        const added = changes.reduce((n, c) => n + c.added.length, 0);
        const changed = changes.reduce((n, c) => n + c.changed.length, 0);
        const said = [];
        const atLeast = changes.some((c) => c.atLeast) ? 'at least ' : '';
        if (added) said.push(`${atLeast}${added} new patch record${added === 1 ? '' : 's'}`);
        if (changed) said.push(`${changed} verdict change${changed === 1 ? '' : 's'}`);
        parts.push(`<p class="patch-stack-since__summary" data-since-summary>${said.join(' and ')} across `
          + `${changes.length} of your products.</p>`);
        changes.forEach(({ product, added: newRecs, changed: moved, atLeast: lower }) => {
          const hist = esc(safeHref(product.hist));
          const name = esc(product.name || product.id);
          const rows = [];
          // Newest release first for reading; equal dates keep payload order. Display only: nothing
          // here decides which record is newer than another.
          newRecs.slice().sort((a, b) => String(b[2] || '').localeCompare(String(a[2] || ''))).forEach((r) => {
            const day = releaseDay(r[2]);
            rows.push(`<li class="patch-stack-since__item" data-since-kind="new" data-since-href="${esc(safeHref(r[3]))}">`
              + '<span class="patch-stack-since__tag">New patch</span> '
              + `<a href="${esc(safeHref(r[3]))}">${sinceLabel(r)}</a>`
              + (day ? ` <span class="patch-stack-since__date">released ${esc(day)}</span>` : '')
              + ` <span class="patch-stack-since__verdict" data-since-verdict>${sinceVerdict(r[5], r[12], r[6])}</span></li>`);
          });
          moved.forEach(({ rec: r, was }) => {
            rows.push(`<li class="patch-stack-since__item" data-since-kind="changed" data-since-href="${esc(safeHref(r[3]))}">`
              + '<span class="patch-stack-since__tag">Verdict changed</span> '
              + `<a href="${esc(safeHref(r[3]))}">${sinceLabel(r)}</a>`
              + ` <span class="patch-stack-since__verdict" data-since-verdict>now ${sinceVerdict(r[5], r[12], r[6])}</span>`
              + ` <span class="patch-stack-since__was">was ${was[0] ? esc(scopedVerdict(was[0], was[1])) : 'no verdict yet'}</span></li>`);
          });
          const more = rows.length - SINCE_ROWS;
          const moreText = lower ? 'and at least' : 'and';
          parts.push(`<div class="patch-stack-since__product" data-since-product="${esc(product.id)}">`
            + `<h3 class="patch-stack-since__name">${hist ? `<a href="${hist}">${name}</a>` : name}</h3>`
            + `<ul class="patch-stack-since__list">${rows.slice(0, SINCE_ROWS).join('')}</ul>`
            + (more > 0
              ? `<p class="patch-stack-since__more">${moreText} ${more} more${hist ? ` in its <a href="${hist}">patch history</a>` : ''}.</p>`
              : (lower
                ? `<p class="patch-stack-since__more">and possibly more${hist ? ` in its <a href="${hist}">patch history</a>` : ''}.</p>`
                : ''))
            + '</div>');
        });
      }
      // Subscribing is the way back that needs no visit: the per-product Atom verdict feeds (P8).
      const feeds = products
        .filter((p) => safeHref(p.feed))
        .map((p) => `<a href="${esc(safeHref(p.feed))}" data-since-feed>${esc(p.name || p.id)}</a>`);
      const all = safeHref(feedAll);
      if (feeds.length || all) {
        parts.push('<p class="patch-stack-since__feeds">Get these verdicts in a feed reader without visiting: '
          + (feeds.length ? `the Atom feed for ${feeds.join(', ')}` : '')
          + (all ? `${feeds.length ? ', or ' : ''}<a href="${esc(all)}" data-since-feed-all>the feed of every product</a>` : '')
          + '.</p>');
      }
      return parts.join('');
    };
    // SINCE YOUR LAST VISIT (R3-RET) -- END pure functions.

    const cardHtml = (entry, reason) => {
      const name = esc(entry.name || entry.id);
      const hist = esc(safeHref(entry.hist));
      const parts = [];
      parts.push(`<article class="panel patch-stack-card" data-stack-card="${esc(entry.id)}">`);
      parts.push('<div class="patch-stack-card__head">');
      parts.push(`<h3 class="patch-stack-card__name">${hist ? `<a href="${hist}">${name}</a>` : name}</h3>`);
      if (entry.href) {
        parts.push(`<span class="patch-stack-card__verdict">${verdictHtml(entry.verdict, entry.scope, entry.rank)}</span>`);
      }
      parts.push('</div>');
      if (entry.href) {
        // Whose notes the latest record holds, when the vendor publishes per platform: one
        // platform's article is not "the latest version" for everyone.
        const scope = { windows: 'Windows', macos: 'macOS', windows_macos: 'Windows and macOS' }[String(entry.plat || '')];
        parts.push(`<p class="patch-stack-card__patch"><a href="${esc(safeHref(entry.href))}">${esc(entry.ver)}</a>`
          + (scope ? ` <span class="patch-stack-card__notes-scope">${scope} release notes</span>` : '')
          + (entry.date ? ` <span>Released ${esc(entry.date)}</span>` : '') + '</p>');
        const meta = [];
        meta.push(`${Number(entry.n) || 0} confirmed report${Number(entry.n) === 1 ? '' : 's'}`);
        if (entry.ev) meta.push(esc(entry.ev));
        // `checked` is when the record's newest ACCEPTED report was captured, not the last time
        // collection looked (the monitoring line below states that). So it carries the patch page's
        // label, and it is shown only where the card counts a report.
        if (entry.checked && Number(entry.n) > 0) meta.push(`Newest accepted report captured: ${esc(entry.checked)}`);
        if (entry.mon === 'COLLECTION BLOCKED') meta.push('Collection blocked');
        else if (entry.mon === 'COLLECTION STALE') meta.push('Collection stale');
        else if (entry.mon === 'MONITORING DEGRADED') meta.push('Monitoring degraded');
        parts.push(`<ul class="patch-stack-card__meta"><li>${meta.join('</li><li>')}</li></ul>`);
      } else {
        parts.push('<p class="patch-stack-card__patch patch-stack-card__patch--none">No tracked patch records yet.</p>');
      }
      if (reason) parts.push(`<p class="patch-stack-card__reason">Needs attention: ${esc(reason)}</p>`);
      parts.push(installedHtml(entry));
      parts.push('<div class="patch-card-links patch-stack-card__links">');
      if (entry.href) parts.push(`<a class="patch-source-link patch-source-link--primary" href="${esc(safeHref(entry.href))}">View patch →</a>`);
      if (hist) parts.push(`<a class="patch-source-link" href="${hist}">Product history →</a>`);
      parts.push(`<button type="button" class="patch-stack-unwatch" data-watch-product="${esc(entry.id)}"`
        + ` data-watch-label="${name}" data-watch-text-off="Watch product" data-watch-text-on="Watching"`
        + ` aria-pressed="true"><span data-watch-text>Watching</span></button>`);
      parts.push('</div></article>');
      return parts.join('');
    };

    const STATE_COPY = {
      'CURRENT': 'You are on the newest tracked release.',
      'UPDATE AVAILABLE': 'AUXSAYS tracks a newer stable release than yours.',
      'NEWER TRACKED VERSION EXISTS': 'Newer releases are tracked, but none is a clear update to the one you run.',
      'INSTALLED VERSION NO LONGER TRACKED': 'AUXSAYS no longer tracks the release you saved.',
      // Deliberately states the limit rather than guessing past it. CURRENT would claim the reader
      // is on the newest, UPDATE AVAILABLE that the sibling is newer, and NEWER TRACKED VERSION
      // EXISTS that newer releases are tracked -- all three assert an order nobody recorded.
      'RELEASE ORDER NOT RECORDED': 'Another release on your line published the same day. AUXSAYS does not record which came first.',
      // Release notes for different platforms, or whose platform is unknown, establish no order
      // between the reader's release and the others: it names no target rather than guessing one.
      'PLATFORM APPLICABILITY UNKNOWN': 'AUXSAYS tracks release notes for different platforms but cannot confirm a newer applicable update for your installation.',
    };

    const recLabel = (rec) => {
      const version = esc(rec[0]);
      const build = String(rec[1] || '') ? ` <span class="patch-iv-build">Build ${esc(rec[1])}</span>` : '';
      const beta = rec[4] ? ' <span class="patch-iv-beta">Beta / preview</span>' : '';
      const date = rec[2] ? ` <span class="patch-iv-date">${esc(rec[2])}</span>` : '';
      return `${version}${build}${date}${beta}`;
    };

    // What a release says about itself, straight out of the payload. Nothing is combined, scored or
    // averaged: each line is one field the record already carries.
    const recMeta = (rec) => {
      const bits = [];
      const reports = Number(rec[7]) || 0;
      bits.push(`${reports} confirmed report${reports === 1 ? '' : 's'}`);
      if (rec[8]) bits.push(esc(rec[8]));
      const active = Number(rec[9]) || 0;
      if (active > 0) bits.push(`${active} active vendor issue${active === 1 ? '' : 's'}`);
      // The notes themselves live on the patch page. This says only that the vendor's own notes
      // were captured for this release, which is a field, not a summary of them.
      if (rec[10]) bits.push('Official notes captured');
      return bits;
    };

    // ROLE is carried in TEXT, not only in the styling, so the two releases that matter are still
    // identifiable without colour.
    const ROLE_TEXT = { mine: 'Your version', target: 'Current target' };

    const stepHtml = (step, role, showTie) => {
      const rec = step.rec;
      const href = esc(safeHref(rec[3]));
      // `--tied` exists for the CONNECTOR, not for colour: the steps list draws a continuous rule
      // down its left edge, which reads as sequence. Above a release AUXSAYS cannot place after the
      // one before it, that rule is broken.
      const out = [`<li class="patch-iv-step${role ? ` patch-iv-step--${role}` : ''}`
        + `${step.tied ? ' patch-iv-step--tied' : ''}">`];
      if (showTie) {
        // Same publish date as the entry above it. The repository records no order inside a tied
        // date, so presenting these as consecutive steps would be inventing one.
        out.push('<p class="patch-iv-tied">Published the same day as the release above —'
          + ' AUXSAYS does not record an order within a shared date.</p>');
      }
      out.push('<p class="patch-iv-step__head">');
      if (role) out.push(`<span class="patch-iv-role">${ROLE_TEXT[role]}</span>`);
      out.push(href ? `<a href="${href}">${recLabel(rec)}</a>` : recLabel(rec));
      out.push('</p>');
      if (rec[5]) {
        out.push(`<p class="patch-iv-step__verdict">${verdictHtml(rec[5], rec[12], rec[6])}</p>`);
      }
      const meta = recMeta(rec);
      if (meta.length) out.push(`<ul class="patch-iv-step__meta"><li>${meta.join('</li><li>')}</li></ul>`);
      out.push('</li>');
      return out.join('');
    };

    // THE UPGRADE PATH. Every record shown here, and the order they are shown in, comes from
    // `installedState` -- the same call that produced the state and the target above it. Nothing is
    // re-decided here, so the panel cannot disagree with the sentence it sits under.
    const pathHtml = (product, entry, info) => {
      if (!info || (info.pathKind !== 'upgrade' && info.pathKind !== 'newer'
                    && info.pathKind !== 'tied')) return '';
      const steps = info.path || [];
      const lines = info.lines || [];
      if (!steps.length && !lines.length) return '';
      const upgrade = info.pathKind === 'upgrade';
      const name = esc(product.name || product.id);
      const hist = esc(safeHref(product.hist));
      const out = [`<details class="patch-iv-path" data-iv-path="${esc(product.id)}">`];
      // The accessible name opens with the visible words (WCAG 2.5.3) and then names the product,
      // because a reader hears this summary once per card.
      // The tied label names the shared DATE, not a direction. "Newer tracked releases" over a set
      // AUXSAYS cannot order would be the same wrong claim the state above it just refused to make.
      const label = info.pathKind === 'tied'
        ? 'Released the same day'
        : (upgrade ? 'What changed since my version' : 'Newer tracked releases');
      out.push(`<summary><span class="patch-iv-path__label">${label}</span>`
        + `<span class="patch-iv-for"> — ${name}</span></summary>`);

      if (info.truncatedStart) {
        out.push('<p class="patch-iv-note">Your release is older than the ones listed here, so the'
          + ' releases in between are not shown.</p>');
      }

      // The notice opens a tied RUN rather than repeating on every member of it. GitHub publishes
      // nine changelog entries on one day, which printed the same disclaimer eight times and buried
      // the releases it was explaining.
      const runOpeners = (steps) => steps.map((step, index) =>
        step.tied && !(index > 0 && steps[index - 1].tied));

      out.push('<ol class="patch-iv-steps">');
      if (info.mine) out.push(stepHtml({ rec: info.mine, tied: false }, 'mine', false));
      else {
        out.push('<li class="patch-iv-step patch-iv-step--mine"><p class="patch-iv-step__head">'
          + `<span class="patch-iv-role">${ROLE_TEXT.mine}</span>${esc(entry.v)}`
          + (entry.b ? ` <span class="patch-iv-build">Build ${esc(entry.b)}</span>` : '') + '</p></li>');
      }

      if (upgrade || !info.parallel) {
        const openers = runOpeners(steps);
        steps.forEach((step, index) => {
          out.push(stepHtml(step, upgrade && index === steps.length - 1 ? 'target' : '', openers[index]));
        });
      }
      out.push('</ol>');

      if (info.parallel) {
        // Grouped by servicing line, with no endpoint. These lines run beside the reader's rather
        // than after it, so there is no "next" release among them to point at.
        out.push('<p class="patch-iv-note">These run as separate servicing lines rather than steps'
          + ' after your release, so AUXSAYS does not place them in one sequence.</p>');
        lines.forEach((line) => {
          out.push(`<h4 class="patch-iv-line">${esc(line.version)}</h4>`);
          out.push('<ol class="patch-iv-steps patch-iv-steps--line">');
          const lineOpeners = runOpeners(line.steps);
          line.steps.forEach((step, index) => out.push(stepHtml(step, '', lineOpeners[index])));
          out.push('</ol>');
        });
      }

      if (Number(info.omittedBetas) > 0) {
        out.push(`<p class="patch-iv-note">${Number(info.omittedBetas)} preview release`
          + `${Number(info.omittedBetas) === 1 ? ' is' : 's are'} tracked between these dates and`
          + ' not shown here. AUXSAYS does not treat a preview as a step you have to take.</p>');
      }
      if (Number(info.hidden) > 0) {
        out.push(`<p class="patch-iv-note">+ ${Number(info.hidden)} additional tracked release`
          + `${Number(info.hidden) === 1 ? '' : 's'}`
          + (hist ? ` — <a href="${hist}">open the full history</a>` : '') + '.</p>');
      }
      out.push('</details>');
      return out.join('');
    };

    const installedHtml = (product) => {
      const recs = Array.isArray(product.recs) ? product.recs : [];
      const id = esc(product.id);
      if (!recs.length) return '';
      const entry = readInstalled()[String(product.id).toLowerCase()];
      const out = ['<div class="patch-iv">'];

      if (!entry) {
        out.push('<p class="patch-iv-prompt">Current version <span>not set</span></p>');
      } else {
        const info = installedState(entry, product);
        const state = info.state;
        const latest = info.latest;
        out.push('<dl class="patch-iv-compare">');
        out.push(`<dt>Your version</dt><dd>${esc(entry.v)}`
          + (entry.b ? ` <span class="patch-iv-build">Build ${esc(entry.b)}</span>` : '') + '</dd>');
        if (latest) {
          // A train-scoped target is the newest release on the READER'S line, which on Windows is a
          // different record from the newest tracked one -- 25H2 26200.9550 while 26H1 28000.3086
          // also exists. Calling that "Latest tracked" was accurate only by luck.
          // On a product that publishes notes per platform the target is the newest release with the
          // reader's platform's notes, which another platform's later article does not displace.
          const platformName = { windows: 'Windows', macos: 'macOS', windows_macos: 'Windows and macOS' }[String(info.scopePlatform || '')];
          const latestLabel = info.latestScope === 'line' ? 'Latest on your line'
            : (info.latestScope === 'platform' && platformName ? `Latest ${platformName} release notes`
              : 'Latest tracked');
          out.push(`<dt>${latestLabel}</dt>`
            + `<dd>${esc(latest[0])}`
            + (String(latest[1] || '') ? ` <span class="patch-iv-build">Build ${esc(latest[1])}</span>` : '') + '</dd>');
        }
        out.push('</dl>');
        // The STATE is a relationship between two records. The VERDICT stays whatever the patch
        // record already says -- being several releases behind is not itself advice to update.
        out.push(`<p class="patch-iv-state patch-iv-state--${esc(String(state).toLowerCase().replace(/[^a-z]+/g, '-'))}">`
          + `<strong>${esc(state)}</strong> ${esc(STATE_COPY[state] || '')}</p>`);
        out.push(pathHtml(product, entry, info));
      }

      const shown = recs.slice(0, 24);
      out.push('<details class="patch-iv-picker">');
      const productName = esc(product.name || product.id);
      out.push(`<summary>${entry ? 'Change version' : 'Select version'}`
        + `<span class="patch-iv-for"> for ${productName}</span></summary>`);
      out.push('<ul class="patch-iv-list">');
      shown.forEach((rec) => {
        const current = entry && rec[0] === entry.v && String(rec[1] || '') === String(entry.b || '');
        out.push(`<li><button type="button" class="patch-iv-option${current ? ' is-current' : ''}"`
          + ` data-iv-set="${id}" data-iv-v="${esc(rec[0])}" data-iv-b="${esc(rec[1] || '')}"`
          + ` data-iv-d="${esc(rec[2] || '')}" data-iv-u="${esc(safeHref(rec[3]))}"`
          + `${current ? ' aria-current="true"' : ''}>${recLabel(rec)}</button></li>`);
      });
      out.push('</ul>');
      if (Number(product.more) > 0 && product.hist) {
        out.push(`<p class="patch-iv-more">${Number(product.more)} older tracked release`
          + `${Number(product.more) === 1 ? '' : 's'} not listed — `
          + `<a href="${esc(safeHref(product.hist))}">open the full history</a> and use `
          + `<em>I am on this version</em> on the release you run.</p>`);
      }
      out.push('</details>');
      if (entry) {
        // WCAG 2.5.3: the accessible name must CONTAIN the visible label. "Clear your saved version
        // for X" reads well but does not contain "Clear version", so voice control could not act on
        // the words printed on the button.
        out.push(`<button type="button" class="patch-iv-clear" data-iv-clear="${id}"`
          + ` aria-label="Clear version for ${esc(product.name || product.id)}">Clear version</button>`);
      }
      out.push('</div>');
      return out.join('');
    };

    const renderStack = () => {
      const watched = Array.from(readWatchlist())
        .map((id) => byId.get(id))
        .filter(Boolean)                              // unknown ids in storage simply have no card
        .sort((a, b) => String(a.name || '').localeCompare(String(b.name || '')));

      const isEmpty = watched.length === 0;
      if (emptyPanel) emptyPanel.hidden = !isEmpty;
      if (body) body.hidden = isEmpty;
      if (strip) strip.hidden = isEmpty;
      renderSince(watched);

      // The chooser exists whether the stack is empty or not: in the empty state, and as "Watch
      // more products" under a non-empty stack. It used to be drawn only for an empty stack,
      // inside the empty-state panel that hides once one product is watched, so after the first
      // pick the reader had no way left on this page to add a second product. Each list is drawn
      // once (the catalogue never changes on a page) and the hidden panel hides its copy; after
      // that paintWatchControls only repaints the pressed state. Redrawing here would replace the
      // tag under the reader's focus on every render -- including an installed-version change or
      // another tab's storage event, which have nothing to do with the tags.
      if (chooserTags && !chooserTags.childElementCount) chooserTags.innerHTML = chooserHtml(catalogue);
      if (addTags && !addTags.childElementCount) addTags.innerHTML = chooserHtml(catalogue);
      if (isEmpty) return;

      const flagged = watched.map((entry) => [entry, attentionOf(entry)]).filter(([, reason]) => reason);
      const withEvidence = watched.filter((entry) => (Number(entry.n) || 0) > 0);

      if (attentionGrid) attentionGrid.innerHTML = flagged.map(([entry, reason]) => cardHtml(entry, reason)).join('');
      if (attentionNone) attentionNone.hidden = flagged.length > 0;
      // Every watched product appears under Your Products, including the flagged ones, so the list
      // is the whole stack rather than the leftovers.
      if (allGrid) allGrid.innerHTML = watched.map((entry) => cardHtml(entry, '')).join('');

      const setCount = (selector, value) => {
        const node = document.querySelector(selector);
        if (node) node.textContent = String(value);
      };
      const installedMap = readInstalled();
      const versionsSet = watched.filter((entry) => installedMap[String(entry.id).toLowerCase()]);
      const haveNewer = versionsSet.filter((entry) => {
        const state = installedState(installedMap[String(entry.id).toLowerCase()], entry).state;
        return state === 'UPDATE AVAILABLE' || state === 'NEWER TRACKED VERSION EXISTS';
      });
      setCount('[data-stack-count-watched]', watched.length);
      setCount('[data-stack-count-attention]', flagged.length);
      setCount('[data-stack-count-evidence]', withEvidence.length);
      setCount('[data-stack-count-versions]', versionsSet.length);
      setCount('[data-stack-count-newer]', haveNewer.length);
    };

    // Since your last visit (defined before renderStack's first call, after its definition so the
    // card probe's slice of the helpers above stays DOM-free): storage is read ONCE per page load to pick this visit's baseline, and the
    // snapshot is written after every render. Every access is wrapped: no storage, a throwing
    // accessor or a malformed value all mean no block and no error, and the rest of the page renders.
    const sincePanel = document.querySelector('[data-stack-since]');
    const sinceBody = document.querySelector('[data-stack-since-body]');
    let sinceStored = { prev: null, cur: null };
    let sinceReadable = false;
    try {
      sinceStored = parseVisits(window.localStorage.getItem(VISITS_KEY));
      sinceReadable = true;
    } catch (error) {
      sinceReadable = false;
    }
    const sinceNow = Date.now();
    const sinceBase = sinceReadable ? visitBaseline(sinceStored, sinceNow) : null;

    const renderSince = (watched) => {
      if (!sincePanel || !sinceBody) return;
      let markup = '';
      if (sinceBase && watched.length > 0) {
        // An optional block: whatever goes wrong in it hides it, and the cards still draw.
        try {
          markup = sinceHtml(sinceBase, sinceChanges(sinceBase, watched), watched, sincePanel.dataset.feedAll || '');
        } catch (error) {
          markup = '';
        }
      }
      sinceBody.innerHTML = markup;
      sincePanel.hidden = !markup;
      if (!sinceReadable) return;
      try {
        window.localStorage.setItem(VISITS_KEY, JSON.stringify({
          prev: sinceBase,
          cur: { t: Date.now(), s: visitSnapshot(watched) },
        }));
      } catch (error) {
        // Fail soft: this visit still shows its changes; the next one simply has no baseline.
      }
    };

    document.addEventListener('click', (event) => {
      const setter = event.target.closest('[data-iv-set]');
      if (setter) {
        event.preventDefault();
        setInstalled(setter.dataset.ivSet, {
          v: setter.dataset.ivV || '',
          b: setter.dataset.ivB || '',
          d: setter.dataset.ivD || '',
          u: setter.dataset.ivU || '',
        });
        return;
      }
      const clearer = event.target.closest('[data-iv-clear]');
      if (clearer) {
        event.preventDefault();
        setInstalled(clearer.dataset.ivClear, null);
      }
    });

    document.addEventListener('auxsays:installed-change', () => {
      // renderStack() replaces both grids, so the control that fired this event is destroyed
      // mid-activation -- and unlike the watchlist path, the trigger here is ALWAYS inside the
      // replaced subtree. Without this a keyboard reader lands back on <body> with every picker
      // slammed shut, and has to Tab from the top of the document to change what they just set.
      const active = document.activeElement;
      const wantSet = active && active.dataset ? active.dataset.ivSet : '';
      const wantClear = active && active.dataset ? active.dataset.ivClear : '';
      const wantV = active && active.dataset ? String(active.dataset.ivV || '') : '';
      const wantB = active && active.dataset ? String(active.dataset.ivB || '') : '';
      // A watched product renders TWICE -- once under Needs attention, once under Your products --
      // so a card id alone does not identify the copy the reader is in. Keying by grid as well
      // keeps an expanded panel expanded in the copy they opened it in, and stops focus teleporting
      // them into the other grid on every change.
      const copyKey = (node) => {
        const card = node && node.closest ? node.closest('[data-stack-card]') : null;
        if (!card) return '';
        return `${card.closest('[data-stack-attention-grid]') ? 'attention' : 'all'}|${card.dataset.stackCard}`;
      };
      // Both disclosures in the card, not just the picker. The upgrade panel is opened by the very
      // control whose activation re-renders the card, so leaving it out collapses it every time.
      const DISCLOSURES = ['.patch-iv-picker', '.patch-iv-path'];
      const openKeys = new Set();
      document.querySelectorAll('[data-stack-card]').forEach((card) => {
        const key = `${card.closest('[data-stack-attention-grid]') ? 'attention' : 'all'}|${card.dataset.stackCard}`;
        DISCLOSURES.forEach((selector) => {
          if (card.querySelector(`${selector}[open]`)) openKeys.add(`${key}|${selector}`);
        });
      });
      const activeCopy = copyKey(active);

      renderStack();
      paintWatchControls();

      document.querySelectorAll('[data-stack-card]').forEach((card) => {
        const key = `${card.closest('[data-stack-attention-grid]') ? 'attention' : 'all'}|${card.dataset.stackCard}`;
        DISCLOSURES.forEach((selector) => {
          const node = card.querySelector(selector);
          if (node && openKeys.has(`${key}|${selector}`)) node.open = true;
        });
      });
      const sameOption = (node) => String(node.dataset.ivV || '') === wantV
        && String(node.dataset.ivB || '') === wantB;
      const sameCopy = (node) => !activeCopy || copyKey(node) === activeCopy;
      const options = wantSet
        ? Array.from(document.querySelectorAll('[data-iv-set="' + wantSet + '"]'))
        : [];
      const mine = options.filter(sameCopy);
      const clearSummaries = wantClear
        ? Array.from(document.querySelectorAll('[data-stack-card="' + wantClear + '"] .patch-iv-picker summary'))
        : [];
      const target = wantSet
        ? (mine.find(sameOption) || options.find(sameOption) || mine[0] || options[0] || null)
        : (wantClear
          ? (clearSummaries.filter(sameCopy)[0] || clearSummaries[0] || null)
          : null);
      if (target) target.focus({ preventScroll: true });

      // Otherwise setting a version is a silent DOM swap: there was no live region on the page.
      const live = document.querySelector('[data-stack-live]');
      if (live && (wantSet || wantClear)) {
        const id = String(wantSet || wantClear).toLowerCase();
        const product = byId.get(id);
        const saved = readInstalled()[id];
        live.textContent = product
          ? (saved
            ? product.name + ': your version is now ' + saved.v + (saved.b ? ' build ' + saved.b : '') + '.'
            : product.name + ': your saved version was cleared.')
          : '';
      }
    });

    renderStack();
    paintWatchControls();
    document.addEventListener('auxsays:watchlist-change', (event) => {
      // Only rescue focus this re-render actually destroyed. Treating "focus is on <body>" as
      // lost would let a background tab's storage event yank the caret away from someone who was
      // merely scrolling.
      const hadFocus = document.activeElement;
      const wasOnACard = !!(hadFocus && hadFocus.closest && hadFocus.closest('[data-stack-card]'));
      // THE CHOOSER TAG THIS CHANGE IS ABOUT: the one the reader activated (pointer or keyboard;
      // Safari does not focus a clicked button, so focus alone cannot say which), else the one
      // focus is on (another tab's change). Tags are never redrawn, so it is still in the page.
      const inChooser = (node) => !!(node && node.closest
        && node.closest('[data-stack-chooser-tags], [data-stack-add-tags]'));
      const detail = (event && event.detail) || {};
      const source = detail.source || null;
      const tag = inChooser(source) ? source : (inChooser(hadFocus) ? hadFocus : null);
      // Where the reader saw the tag: for their own pick, where it was when they used it.
      let before = null;
      if (tag && tag === source && typeof detail.sourceTop === 'number') before = detail.sourceTop;
      else if (tag && tag.offsetParent !== null) before = tag.getBoundingClientRect().top;
      renderStack();
      paintWatchControls();
      if (tag && tag.offsetParent !== null) {
        // Same panel. Adding or dropping a product adds or removes a card ABOVE "Watch more
        // products", which pushes the tag the reader is using out from under the pointer (and
        // Safari has no scroll anchoring to hold it; measured in Edge, Chromium's did not hold it
        // either). Scroll by exactly what it moved.
        if (before !== null) {
          const moved = tag.getBoundingClientRect().top - before;
          if (Math.abs(moved) >= 1) window.scrollBy(0, moved);
        }
      } else if (tag) {
        // The first pick hides the empty state and shows the list as "Watch more products" at the
        // foot of the stack; the last unwatch moves it back. The tag the reader used is now hidden,
        // so bring the visible one for the same product into view -- otherwise the next Space or
        // click lands on a tag they cannot see -- and move focus there if it was on the old one.
        // Centred, not 'nearest': measured in Edge, 'nearest' left it flush on the viewport's
        // bottom edge with the rest of the list below the fold.
        const id = String(tag.dataset.watchProduct || '');
        const twin = Array.from(document.querySelectorAll(
          '[data-stack-chooser-tags] [data-watch-product], [data-stack-add-tags] [data-watch-product]'))
          .find((el) => el.dataset.watchProduct === id && el.offsetParent !== null);
        if (twin) {
          if (hadFocus === tag) twin.focus({ preventScroll: true });
          twin.scrollIntoView({ block: 'center' });
        }
      }
      // Separate from the tag cases: in Safari a pointer pick on a tag leaves focus where it was,
      // which can be a card control that this render replaced.
      if (wasOnACard && !document.body.contains(hadFocus)) {
        // The empty state replaces the grid when the last product goes, and `querySelector` finds
        // headings inside a `hidden` section quite happily -- focusing one is a silent no-op that
        // drops the reader at the top of the document.
        const heading = ['.patch-stack-empty h2', '.patch-stack-attention h2', '.patch-stack-all h2', 'h1']
          .map((sel) => document.querySelector(sel))
          .find((el) => el && el.offsetParent !== null);
        if (heading) {
          heading.setAttribute('tabindex', '-1');
          heading.focus({ preventScroll: true });
        }
      }
      // The new card appears above, usually off screen, and the tag only changes its pressed state:
      // say what happened in the page's live region. Only for the reader's own pick on a tag.
      const live = document.querySelector('[data-stack-live]');
      if (live && inChooser(source)) {
        const name = source.dataset.watchLabel || source.dataset.watchProduct || 'This product';
        live.textContent = isWatched(source.dataset.watchProduct)
          ? name + ' added to your stack.' : name + ' removed from your stack.';
      }
    });
  }

  // THE PAGED FEED'S CATALOGUE (G36-02 follow-up). These take no DOM globals, so the suite runs them
  // as shipped under node (scripts/tests/test_feed_discovery.py, [J]).
  // A card is the patch page its headline links: the same link the deploy gate counts.
  const feedCardHref = (card) => card.querySelector('a.patch-identity')?.getAttribute('href') || '';

  // PAGES. The pager prints one link per feed page, page 1 first. Of the links on this site's own
  // origin, `urls` is every page but this one, in that order, by origin and path only (no query, no
  // hash), and `before` is how many of them come ahead of this page: their cards go ahead of its own.
  const feedPagePlan = (links, origin) => {
    const sameSite = links.filter((link) => link.origin === origin);
    return {
      urls: sameSite.filter((link) => link.getAttribute('aria-current') !== 'page')
        .map((link) => link.origin + link.pathname),
      before: Math.max(0, sameSite.findIndex((link) => link.getAttribute('aria-current') === 'page')),
    };
  };

  // ORDER. The build prints one list, page 1's cards then page 2's and so on, and the feed's sorts
  // are stable: equal keys keep the order the cards are held in. Held as "this page, then the
  // others", a sort from page 8 put page 8's records ahead of their equals from page 1, so the same
  // search answered in a different order on every page. The catalogue is held in the build's order:
  // the pages before this one, this page's own cards, then the pages after it.
  // DUPLICATES. Pages are cut by position, so a new record pushes the others along and two pages
  // from different moments can both hold one. Each patch is held once, by its link: this page's own
  // card wins, then the first in feed order.
  // `pages` holds the other pages' cards in pager order and `pagesBefore` says how many come first;
  // `adopt` makes a fetched card this document's. Returns the catalogue in feed order, plus the
  // adopted cards that go ahead of this page's own (`ahead`) and after them (`behind`).
  const assembleFeedCatalog = (ownCards, pages, pagesBefore, adopt) => {
    const seen = new Set(ownCards.map(feedCardHref).filter(Boolean));
    const take = (group) => group.flat().filter((card) => {
      const href = feedCardHref(card);
      if (href && seen.has(href)) return false;
      if (href) seen.add(href);
      return true;
    }).map(adopt);
    const ahead = take(pages.slice(0, pagesBefore));
    const behind = take(pages.slice(pagesBefore));
    return { cards: ahead.concat(ownCards, behind), ahead, behind };
  };

  // BUILD. Every feed page carries the feed's stamp on the pager (data-feed-build: a digest of every
  // card's link and page, _plugins/patch_feed_pages.rb), so it changes only when the feed does. Pages
  // of two different feeds disagree on where each page starts, so a search across them misses records
  // at every seam and shows others twice. Returns the index of each fetched page whose stamp is not
  // this page's own; a missing stamp, on either side, never matches.
  const feedPagesFromOtherBuilds = (ownBuild, builds) => builds
    .map((build, at) => (ownBuild && build === ownBuild ? -1 : at))
    .filter((at) => at >= 0);

  // Fetches the `count` other pages through `fetchPage(at, cache)`, which resolves to
  // { build, cards }. A page from another build is fetched ONCE more, past the browser's cache (the
  // host lets a page be cached for ten minutes, so a deploy can leave one page old); if any page
  // still differs this resolves null, and the controls stay on this page's cards.
  const loadFeedPages = (count, ownBuild, fetchPage) => Promise.all(
    Array.from({ length: count }, (_, at) => fetchPage(at, 'default')),
  ).then((pages) => {
    const stale = feedPagesFromOtherBuilds(ownBuild, pages.map((page) => page.build));
    if (!stale.length) return pages;
    return Promise.all(stale.map((at) => fetchPage(at, 'no-cache'))).then((again) => {
      stale.forEach((at, k) => { pages[at] = again[k]; });
      return feedPagesFromOtherBuilds(ownBuild, pages.map((page) => page.build)).length ? null : pages;
    });
  });

  // The catalogue's outcome, as the controls' state: 'complete' with every page's cards in feed order;
  // 'mixed' when a page is still from another feed after its retry; 'failed' when a page could not be
  // loaded. The last two hold no catalogue: the controls stay on this page's cards.
  const loadFeedCatalog = (ownCards, count, pagesBefore, ownBuild, fetchPage, adopt) => loadFeedPages(count, ownBuild, fetchPage)
    .then((pages) => {
      if (!pages) {
        return { state: 'mixed', catalog: null };
      }
      return { state: 'complete', catalog: assembleFeedCatalog(ownCards, pages.map((page) => page.cards), pagesBefore, adopt) };
    })
    .catch(() => ({ state: 'failed', catalog: null }));

  // What the feed shows for a catalogue state. With a control engaged (`wide`) the controls answer
  // over every page, so the pager, which describes this page, is hidden, except when the answer is
  // this page's alone ('failed', 'mixed'); the status line says which answer it is. `shown` is how
  // many cards match, `total` the feed's size.
  const feedCatalogView = (state, wide, shown, total) => {
    const pageOnly = state === 'failed' || state === 'mixed';
    let message = '';
    if (wide && state === 'loading') message = `Searching all ${total} tracked patches…`;
    else if (wide && state === 'failed') message = 'Showing matches from this page only: the other pages of the feed could not be loaded.';
    else if (wide && state === 'mixed') message = 'Showing matches from this page only: the feed was updated after this page loaded. Reload to search every page.';
    else if (wide) message = `${shown} of ${total} tracked patches match, from every page of the feed.`;
    return { pagerHidden: wide && !pageOnly, message };
  };

  // Patch Feed controls: company/software hierarchy filters, compact type/category controls, and sorting.
  const patchFeed = document.getElementById('patch-feed');
  const patchArchiveFeed = document.getElementById('patch-archive-feed');
  const patchArchiveWrap = document.getElementById('patch-archive-wrap');
  const feedPager = document.querySelector('[data-feed-pages]');
  const feedStatus = document.querySelector('[data-feed-status]');
  const patchSourceGrid = document.getElementById('patch-source-grid');
  const patchSearch = document.getElementById('patch-search');
  const patchCompanySelect = document.getElementById('patch-company-select');
  const patchSoftwareSelect = document.getElementById('patch-software-select');
  const filterChips = Array.from(document.querySelectorAll('#patch-filter-chips [data-filter]'));
  const sortChips = Array.from(document.querySelectorAll('#patch-sort-chips [data-sort]'));
  const priorityChips = Array.from(document.querySelectorAll('#patch-priority-chips [data-priority]'));

  const normalizeLane = (value) => {
    const lane = String(value || '').trim().toLowerCase();
    if (lane === 'core') return 'company';
    if (lane === 'expansion') return 'software';
    // `edge` is a COVERAGE TIER -- how deeply AUXSAYS tracks a company -- and it used to display as
    // "Watchlist". That word now belongs to the visitor's own product list, and one name cannot
    // mean both the site's classification and the reader's personal selection.
    if (lane === 'edge') return 'emerging';
    return lane;
  };
  const normalizeStatus = (value) => {
    const status = String(value || '').trim().toLowerCase().replace(/\s+/g, '-');
    if (status === 'insufficient') return 'insufficient-data';
    return status;
  };

  if ((patchFeed || patchSourceGrid) && (filterChips.length || sortChips.length || priorityChips.length || patchCompanySelect || patchSoftwareSelect || patchSearch)) {
    let allCards = Array.from(document.querySelectorAll('.patch-card'));
    const sourceCards = Array.from(document.querySelectorAll('[data-source-card="true"]'));
    // THE FEED IS PAGED (G36-02): this page holds one slice of the catalogue, and the pager's plain
    // links name every other page. The first search, filter, sort or My Watchlist toggle fetches
    // those pages once and adopts their server-rendered cards, so every control still answers over
    // the whole catalogue with the exact cards (and verdict lines) the build rendered. With nothing
    // engaged, only this page's own cards show and the pager stays the way through.
    // Only this site's own pages, read like a link click and carrying nothing of the visitor's: no
    // cookies, no query, no body. The watchlist stays in this browser (see /privacy/).
    const feedPlan = feedPagePlan(feedPager ? Array.from(feedPager.querySelectorAll('a[data-feed-page-link]')) : [],
      window.location.origin);
    const otherPageUrls = feedPlan.urls;
    // How many of those pages come before this one: their cards go ahead of this page's own.
    const pagesBefore = feedPlan.before;
    const ownBuild = feedPager?.dataset.feedBuild || '';
    const feedTotal = Number(feedPager?.dataset.feedTotal || 0) || allCards.length;
    // 'page' = only this page's cards are here; 'loading'; 'complete'; 'failed' or 'mixed' (another
    // page could not be loaded, or came from another build): both stay on this page's cards.
    let catalogState = otherPageUrls.length ? 'page' : 'complete';
    let currentFilter = 'all';
    let currentSort = 'latest';
    let currentLane = 'all';
    let currentCompany = 'all';
    let currentSoftware = 'all';
    let watchlistOnly = false;
    let watchedIds = readWatchlist();
    const riskRank = { negative: 3, moderate: 2, positive: 1, 'insufficient-data': 0, insufficient: 0 };
    const priorityRank = { company: 3, software: 2, emerging: 1, core: 3, expansion: 2, edge: 1 };

    const includesToken = (tokens, token) => {
      if (!token || token === 'all') return true;
      return String(tokens || '').toLowerCase().split(/\s+/).includes(String(token).toLowerCase());
    };

    const matchesUpdateFilters = (card, query) => {
      const haystack = [card.dataset.title, card.dataset.product, card.dataset.company, card.dataset.summary].join(' ').toLowerCase();
      const type = String(card.dataset.type || '').toLowerCase();
      const category = String(card.dataset.category || '').toLowerCase();
      const lane = normalizeLane(card.dataset.priority);
      const companyId = String(card.dataset.companyId || '').toLowerCase();
      const productId = String(card.dataset.productId || '').toLowerCase();
      const filterPass = currentFilter === 'all' || type.includes(currentFilter) || category.includes(currentFilter);
      const lanePass = currentLane === 'all' || lane === currentLane;
      const companyPass = currentCompany === 'all' || companyId === currentCompany;
      const softwarePass = currentSoftware === 'all' || productId === currentSoftware;
      const queryPass = !query || haystack.includes(query);
      // My Watchlist is the visitor's own list, so it filters on the canonical product id and
      // nothing else -- not the title, the logo, the company or the slug.
      const watchlistPass = !watchlistOnly || watchedIds.has(productId);
      return filterPass && lanePass && companyPass && softwarePass && queryPass && watchlistPass;
    };

    const matchesCompanyFilters = (card, query) => {
      const haystack = [card.dataset.title, card.dataset.product, card.dataset.company, card.dataset.summary].join(' ').toLowerCase();
      const type = String(card.dataset.type || '').toLowerCase();
      const category = String(card.dataset.category || '').toLowerCase();
      const lane = normalizeLane(card.dataset.priority);
      const companyId = String(card.dataset.companyId || '').toLowerCase();
      const productIds = String(card.dataset.products || '').toLowerCase();
      const filterPass = currentFilter === 'all' || type.includes(currentFilter) || category.includes(currentFilter);
      const lanePass = currentLane === 'all' || currentLane === 'company' || lane === currentLane;
      const companyPass = currentCompany === 'all' || companyId === currentCompany;
      const softwarePass = currentSoftware === 'all' || includesToken(productIds, currentSoftware);
      const queryPass = !query || haystack.includes(query);
      // NO watchlist gate here, deliberately. These are the company DISCOVERY cards -- the only
      // place to ADD products -- and they ship with data-product-id="", so filtering them by the
      // visitor's list would empty the grid exactly when someone is trying to build that list.
      return filterPass && lanePass && companyPass && softwarePass && queryPass;
    };

    const isDefaultView = (query) => !query && currentFilter === 'all' && currentLane === 'all'
      && currentCompany === 'all' && currentSoftware === 'all' && !watchlistOnly && currentSort === 'latest';

    // The one request this script makes: another page of this feed, by its pager link's origin and
    // path, without cookies. `cache` is 'default', or 'no-cache' for the one retry past the browser
    // cache (loadFeedPages).
    const fetchFeedPage = (at, cache) => fetch(otherPageUrls[at], { credentials: 'omit', cache }).then((response) => {
      if (!response.ok) throw new Error(`feed page ${otherPageUrls[at]}: HTTP ${response.status}`);
      return response.text();
    }).then((html) => {
      const doc = new DOMParser().parseFromString(html, 'text/html');
      return {
        build: doc.querySelector('[data-feed-pages]')?.dataset.feedBuild || '',
        cards: Array.from(doc.querySelectorAll('#patch-feed .patch-card, #patch-archive-feed .patch-card')),
      };
    });

    const adoptFeedCard = (node) => {
      const card = document.importNode(node, true);
      card.dataset.feedImported = 'true';
      card.hidden = true;
      card.style.display = 'none';
      return card;
    };
    const feedHomeOf = (card) => (card.dataset.kind === 'archived' ? patchArchiveFeed : patchFeed);

    // Loaded once; a failure is not retried from here (the reschedule below would loop on it), so
    // the controls fall back to this page and the status line says so.
    const loadCatalog = () => {
      if (catalogState !== 'page') return;
      catalogState = 'loading';
      loadFeedCatalog(allCards, otherPageUrls.length, pagesBefore, ownBuild, fetchFeedPage, adoptFeedCard).then(({ state, catalog }) => {
        if (catalog) {
          // The DOM in the same order: the earlier pages' cards ahead of this page's own, the later
          // pages' cards after them.
          [patchFeed, patchArchiveFeed].forEach((home) => {
            if (!home) return;
            const lead = document.createDocumentFragment();
            catalog.ahead.filter((card) => feedHomeOf(card) === home).forEach((card) => lead.appendChild(card));
            home.insertBefore(lead, home.firstChild);
            catalog.behind.filter((card) => feedHomeOf(card) === home).forEach((card) => home.appendChild(card));
          });
          allCards = catalog.cards;
        }
        catalogState = state;
        schedulePatchFeed();
      }).catch(() => {
        catalogState = 'failed';
        schedulePatchFeed();
      });
    };

    const applyPatchFeed = () => {
      const query = (patchSearch?.value || '').toLowerCase().trim();
      watchedIds = readWatchlist();
      const visibleUpdates = [];
      const visibleSources = [];
      const catalogWide = !isDefaultView(query);
      if (catalogWide) loadCatalog();

      allCards.forEach((card) => {
        // Another page's card shows only while a control is engaged; otherwise it is that page's.
        const inScope = catalogWide || card.dataset.feedImported !== 'true';
        const isVisible = inScope && matchesUpdateFilters(card, query);
        card.hidden = !isVisible;
        card.classList.toggle('is-hidden', !isVisible);
        card.classList.toggle('is-filter-hidden', !isVisible);
        card.style.display = isVisible ? '' : 'none';
        if (isVisible) visibleUpdates.push(card);
      });

      visibleUpdates.sort((a, b) => {
        if (currentSort === 'company') return (a.dataset.company || '').localeCompare(b.dataset.company || '');
        if (currentSort === 'software' || currentSort === 'product') return (a.dataset.product || '').localeCompare(b.dataset.product || '');
        if (currentSort === 'risk') {
          const delta = (riskRank[normalizeStatus(b.dataset.status)] || 0) - (riskRank[normalizeStatus(a.dataset.status)] || 0);
          if (delta !== 0) return delta;
        }
        return Number(b.dataset.date || 0) - Number(a.dataset.date || 0);
      });

      const currentFragment = document.createDocumentFragment();
      const archiveFragment = document.createDocumentFragment();
      let archivedShown = 0;
      visibleUpdates.forEach((card) => {
        if (card.dataset.kind === 'archived') {
          archiveFragment.appendChild(card);
          archivedShown += 1;
        } else currentFragment.appendChild(card);
      });
      if (patchFeed) patchFeed.appendChild(currentFragment);
      if (patchArchiveFeed) patchArchiveFeed.appendChild(archiveFragment);
      if (patchArchiveWrap) patchArchiveWrap.hidden = archivedShown === 0;
      // The pager describes this page; while the controls answer over every page it would mislead.
      const feedView = feedCatalogView(catalogState, catalogWide, visibleUpdates.length, feedTotal);
      if (feedPager) feedPager.hidden = feedView.pagerHidden;
      if (feedStatus) {
        feedStatus.textContent = feedView.message;
        feedStatus.hidden = !feedView.message;
      }

      // Two different silences, two different answers. "You have not chosen anything yet" needs a
      // way to start choosing; "nothing is happening to your products" is good news and must not
      // read as a broken page.
      const emptyPanel = document.getElementById('patch-watchlist-empty');
      if (emptyPanel) {
        // Not while the other pages are still arriving: their cards may be the visitor's.
        const showEmpty = watchlistOnly && visibleUpdates.length === 0 && catalogState !== 'loading';
        emptyPanel.hidden = !showEmpty;
        if (showEmpty) {
          const nothingWatched = watchedIds.size === 0;
          emptyPanel.querySelectorAll('[data-watchlist-empty="none-watched"]').forEach((n) => { n.hidden = !nothingWatched; });
          emptyPanel.querySelectorAll('[data-watchlist-empty="no-matches"]').forEach((n) => { n.hidden = nothingWatched; });
        }
      }

      sourceCards.forEach((card) => {
        const isVisible = matchesCompanyFilters(card, query);
        card.hidden = !isVisible;
        card.classList.toggle('is-hidden', !isVisible);
        card.classList.toggle('is-filter-hidden', !isVisible);
        card.style.display = isVisible ? '' : 'none';
        if (isVisible) visibleSources.push(card);
      });

      if (patchSourceGrid) {
        if (currentSort === 'latest') {
          visibleSources.sort((a, b) => {
            const dateDelta = Number(b.dataset.date || 0) - Number(a.dataset.date || 0);
            if (dateDelta !== 0) return dateDelta;
            const countDelta = Number(b.dataset.updateCount || 0) - Number(a.dataset.updateCount || 0);
            if (countDelta !== 0) return countDelta;
            return (a.dataset.company || '').localeCompare(b.dataset.company || '');
          });
        } else if (currentSort === 'software' || currentSort === 'product') {
          visibleSources.sort((a, b) => (a.dataset.product || '').localeCompare(b.dataset.product || '') || (a.dataset.company || '').localeCompare(b.dataset.company || ''));
        } else if (currentSort === 'risk') {
          visibleSources.sort((a, b) => (priorityRank[normalizeLane(b.dataset.watchPriority || b.dataset.priority)] || 0) - (priorityRank[normalizeLane(a.dataset.watchPriority || a.dataset.priority)] || 0) || (a.dataset.company || '').localeCompare(b.dataset.company || ''));
        } else {
          visibleSources.sort((a, b) => (a.dataset.company || '').localeCompare(b.dataset.company || ''));
        }
        const sourceFragment = document.createDocumentFragment();
        visibleSources.forEach((card, index) => {
          card.style.order = String(index);
          sourceFragment.appendChild(card);
        });
        patchSourceGrid.appendChild(sourceFragment);
      }
    };

    const schedulePatchFeed = rafDebounce(applyPatchFeed);

    patchSearch?.addEventListener('input', schedulePatchFeed, { passive: true });
    patchCompanySelect?.addEventListener('change', () => {
      currentCompany = String(patchCompanySelect.value || 'all').toLowerCase();
      schedulePatchFeed();
    });
    patchSoftwareSelect?.addEventListener('change', () => {
      currentSoftware = String(patchSoftwareSelect.value || 'all').toLowerCase();
      schedulePatchFeed();
    });
    filterChips.forEach((chip) => chip.addEventListener('click', () => {
      filterChips.forEach((c) => c.classList.remove('is-active'));
      chip.classList.add('is-active');
      currentFilter = String(chip.dataset.filter || 'all').toLowerCase();
      schedulePatchFeed();
    }));
    priorityChips.forEach((chip) => chip.addEventListener('click', () => {
      priorityChips.forEach((c) => c.classList.remove('is-active'));
      chip.classList.add('is-active');
      currentLane = normalizeLane(chip.dataset.priority || 'all');
      schedulePatchFeed();
    }));
    sortChips.forEach((chip) => chip.addEventListener('click', () => {
      sortChips.forEach((c) => c.classList.remove('is-active'));
      chip.classList.add('is-active');
      currentSort = String(chip.dataset.sort || 'latest').toLowerCase();
      schedulePatchFeed();
    }));

    // My Watchlist is a toggle, not a member of a one-of-many chip row: it narrows whatever the
    // other filters already selected rather than replacing them, so the visitor can still search
    // or sort inside their own list.
    const watchlistChip = document.querySelector('[data-watchlist-filter]');
    watchlistChip?.addEventListener('click', () => {
      watchlistOnly = !watchlistOnly;
      watchlistChip.classList.toggle('is-active', watchlistOnly);
      watchlistChip.setAttribute('aria-pressed', watchlistOnly ? 'true' : 'false');
      schedulePatchFeed();
    });

    document.querySelector('[data-watchlist-action="clear"]')?.addEventListener('click', () => {
      writeWatchlist(new Set());
      syncWatchControls();
      schedulePatchFeed();
    });

    // Watching a product from a discovery card re-filters immediately; the list the visitor is
    // looking at is the list they are building.
    document.addEventListener('auxsays:watchlist-change', schedulePatchFeed);

    applyPatchFeed();
  }

  // Company software selector: keep all cards visible, but promote the selected software to the first slot.
  document.querySelectorAll('[data-software-selector]').forEach((selector) => {
    const chips = Array.from(selector.querySelectorAll('[data-product-select]'));
    const grid = selector.parentElement ? selector.parentElement.querySelector('[data-product-grid]') : null;
    if (!grid || !chips.length) return;

    const cards = Array.from(grid.querySelectorAll('[data-product-card]'));
    const originalOrder = cards.slice();

    const renderOrder = (selectedId) => {
      const normalized = String(selectedId || 'all');
      const ordered = originalOrder.slice();
      if (normalized !== 'all') {
        const selectedCard = ordered.find((card) => card.dataset.productCard === normalized);
        if (selectedCard) {
          const remaining = ordered.filter((card) => card !== selectedCard);
          ordered.splice(0, ordered.length, selectedCard, ...remaining);
        }
      }
      ordered.forEach((card, index) => {
        card.classList.toggle('is-selected-software', normalized !== 'all' && card.dataset.productCard === normalized);
        card.style.order = String(index);
      });
    };

    chips.forEach((chip) => {
      chip.addEventListener('click', () => {
        chips.forEach((item) => item.classList.remove('is-active'));
        chip.classList.add('is-active');
        renderOrder(chip.dataset.productSelect || 'all');
      });
    });

    renderOrder('all');
  });

  // Card click-through: make source/product cards clickable while preserving explicit links/buttons.
  document.querySelectorAll('[data-card-href]').forEach((card) => {
    const openCard = () => {
      const href = card.getAttribute('data-card-href');
      if (href) window.location.href = href;
    };
    card.addEventListener('click', (event) => {
      if (event.target.closest('a, button, input, select, textarea')) return;
      openCard();
    });
    card.addEventListener('keydown', (event) => {
      if (event.key !== 'Enter' && event.key !== ' ') return;
      if (event.target.closest('a, button, input, select, textarea')) return;
      event.preventDefault();
      openCard();
    });
  });


});

/* PATCH PAGE SECTION NUMBERS AND CONNECTOR LINE (aux-update.html, split layout from 1180px).
 *
 * Numbers follow the sections as the reader SEES them (top to bottom), not their order in the source:
 * the content grid places sections with CSS `order`, and a section that is not rendered for a record
 * gets no number, so the list never skips one. The same number is written onto the matching link in
 * the section list. Between consecutive numbers a short line segment is drawn; each fills, in the
 * theme's gradient, as the reading line passes it. Everything here is decoration on top of a page that
 * is complete without it: on narrow screens, or if this never runs, the page is unchanged. */
document.addEventListener('DOMContentLoaded', () => {
  const main = document.querySelector('.update-split-main');
  const nav = document.querySelector('.update-section-nav');
  if (!main || !nav) return;
  const wide = window.matchMedia('(min-width: 1180px)');
  const links = Array.from(nav.querySelectorAll('a[href^="#"]'));
  const rail = document.createElement('div');
  rail.className = 'update-rail';
  rail.setAttribute('aria-hidden', 'true');
  main.appendChild(rail);
  let marks = [];
  let segs = [];
  const GAP = 22;

  const sectionsInView = () => {
    const ids = links.map((a) => a.getAttribute('href').slice(1));
    return ids.map((id) => document.getElementById(id))
      .filter((el) => el && main.contains(el) && el.getClientRects().length > 0)
      .sort((a, b) => a.getBoundingClientRect().top - b.getBoundingClientRect().top);
  };

  const numberLinks = (sections) => {
    links.forEach((a) => { delete a.dataset.secN; });
    sections.forEach((el, i) => {
      const n = String(i + 1).padStart(2, '0');
      links.filter((a) => a.getAttribute('href') === `#${el.id}`).forEach((a) => { a.dataset.secN = n; });
    });
    // List the links in the same order, so 01, 02, 03 read down the list as they read down the page.
    // Links to sections that are not shown, and links off the page, keep their order after them.
    const ordered = sections.map((el) => links.find((a) => a.getAttribute('href') === `#${el.id}`))
      .filter((a) => a && a.parentNode === nav);
    const rest = Array.from(nav.children).filter((c) => !ordered.includes(c));
    ordered.concat(rest).forEach((c) => nav.appendChild(c));
  };

  const build = () => {
    const sections = sectionsInView();
    numberLinks(sections);
    rail.textContent = '';
    marks = [];
    segs = [];
    if (!wide.matches || sections.length === 0) return;
    const top0 = main.getBoundingClientRect().top;
    const ys = sections.map((el) => {
      const head = el.querySelector(':scope > summary') || el;
      const r = head.getBoundingClientRect();
      const lineH = Math.min(r.height, 44);
      return (head === el ? r.top + 32 : r.top + lineH / 2) - top0;
    });
    ys.forEach((y, i) => {
      const num = document.createElement('span');
      num.className = 'update-rail-num';
      num.textContent = String(i + 1).padStart(2, '0');
      num.style.top = `${y}px`;
      rail.appendChild(num);
      marks.push({ y, el: num, id: sections[i].id });
    });
    const total = ys[ys.length - 1] - ys[0];
    rail.style.setProperty('--rail-h', `${Math.max(total, 1)}px`);
    for (let k = 0; k < ys.length - 1; k += 1) {
      const a = ys[k] + GAP;
      const b = ys[k + 1] - GAP;
      if (b - a < 8) continue;
      const seg = document.createElement('span');
      seg.className = 'update-rail-seg';
      seg.style.top = `${a}px`;
      seg.style.height = `${b - a}px`;
      const fill = document.createElement('i');
      fill.style.setProperty('--rail-y', `${ys[0] - a}px`);
      seg.appendChild(fill);
      rail.appendChild(seg);
      segs.push({ a, b, fill });
    }
    paint();
  };

  const paint = () => {
    if (!marks.length) return;
    const read = window.innerHeight * 0.42 - main.getBoundingClientRect().top;
    const atEnd = window.innerHeight + window.scrollY >= document.documentElement.scrollHeight - 4;
    segs.forEach((s) => {
      const p = atEnd ? 1 : Math.max(0, Math.min(1, (read - s.a) / (s.b - s.a)));
      s.fill.style.setProperty('--f', p.toFixed(3));
    });
    let cur = 0;
    marks.forEach((m, i) => { if (read >= m.y - 8) cur = i; });
    if (atEnd) cur = marks.length - 1;
    marks.forEach((m, i) => {
      m.el.classList.toggle('is-current', i === cur);
      m.el.classList.toggle('is-reached', i < cur);
    });
    links.forEach((a) => a.classList.toggle('is-current', a.getAttribute('href') === `#${marks[cur].id}`));
  };

  let queued = 0;
  const soon = () => {
    if (queued) return;
    queued = window.requestAnimationFrame(() => { queued = 0; build(); });
  };
  window.addEventListener('scroll', () => window.requestAnimationFrame(paint), { passive: true });
  window.addEventListener('resize', soon);
  if (wide.addEventListener) wide.addEventListener('change', soon);
  if (window.ResizeObserver) new ResizeObserver(soon).observe(main);
  main.addEventListener('toggle', soon, true);
  if (document.fonts && document.fonts.ready) document.fonts.ready.then(soon);

  // A link to a closed section opens it, so the jump lands on its content rather than on a bare heading.
  links.forEach((a) => {
    a.addEventListener('click', () => {
      const target = document.getElementById(a.getAttribute('href').slice(1));
      if (target && target.tagName === 'DETAILS' && !target.open) target.open = true;
    });
  });
  build();
});
