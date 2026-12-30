'use strict';
(function () {
  const el = (id) => document.getElementById(id);
  const state = { repositories: [], query: '', ownership: 'ALL', category: 'ALL' };
  function node(tag, value, className) {
    const item = document.createElement(tag);
    if (value !== undefined && value !== null) item.textContent = String(value);
    if (className) item.className = className;
    return item;
  }
  function linkFor(repo) {
    const identity = String(repo.repository || '').split('/');
    if (identity.length !== 2 || identity.some(part => !/^[A-Za-z0-9_.-]+$/.test(part))) {
      return node('span', repo.repository || 'Unknown repository');
    }
    const a = node('a', repo.repository);
    a.href = 'https://github.com/' + encodeURIComponent(identity[0]) + '/' + encodeURIComponent(identity[1]);
    a.target = '_blank';
    a.rel = 'noopener noreferrer';
    return a;
  }
  function filtered() {
    const q = state.query.trim().toLowerCase();
    return state.repositories.filter((r) => {
      const hay = [r.repository, r.owner, r.category, r.capability_role || '', r.capability_description || ''].join(' ').toLowerCase();
      return (!q || hay.includes(q)) && (state.ownership === 'ALL' || r.ownership_class === state.ownership) &&
        (state.category === 'ALL' || r.category === state.category);
    });
  }
  function renderStats() {
    const root = el('stats');
    root.replaceChildren();
    const counts = [
      ['Repositories', state.repositories.length],
      ['Account-owned', state.repositories.filter(r => r.owner_scope === 'ACCOUNT').length],
      ['Organization-owned', state.repositories.filter(r => r.owner_scope === 'ORGANIZATION').length],
      ['Forks unverified', state.repositories.filter(r => r.fork_status === 'UNKNOWN').length],
      ['Unclassified', state.repositories.filter(r => r.category === 'UNCLASSIFIED').length]
    ];
    counts.forEach(([label, count]) => {
      const card = node('div', undefined, 'stat');
      card.append(node('b', count), node('span', label, 'muted'));
      root.append(card);
    });
  }
  function renderRelationships() {
    const names = new Map();
    state.repositories.forEach(r => {
      const key = r.repository.split('/').pop().toLowerCase();
      if (!names.has(key)) names.set(key, []);
      names.get(key).push(r.repository);
    });
    const duplicateGroups = Array.from(names.values()).filter(group => group.length > 1);
    const root = el('relationships');
    root.replaceChildren();
    root.append(node('p', 'Same-name repositories across owner scopes: ' + duplicateGroups.length + '. These are name collisions/related candidates only; no fork relationship is inferred.'));
    duplicateGroups.forEach(group => {
      const row = node('p');
      group.forEach((name, i) => {
        if (i) row.append(document.createTextNode('  ↔  '));
        const repo = state.repositories.find(r => r.repository === name);
        if (repo) row.append(linkFor(repo));
      });
      root.append(row);
    });
    if (!duplicateGroups.length) root.append(node('p', 'No duplicate repository names were present in this snapshot.'));
  }
  function renderRows() {
    const root = el('rows');
    root.replaceChildren();
    const rows = filtered();
    if (!rows.length) {
      const tr = node('tr'); const td = node('td', 'No repositories match these filters.', 'empty');
      td.colSpan = 6; tr.append(td); root.append(tr); return;
    }
    rows.forEach(r => {
      const tr = node('tr');
      const name = node('td'); name.append(linkFor(r)); name.append(node('div', r.default_branch ? 'default: ' + r.default_branch : 'default branch unknown', 'muted')); tr.append(name);
      const owner = node('td'); owner.append(node('span', r.ownership_class === 'ACCOUNT_OWNED_CURRENT_OWNER' ? 'AppelJr account' : 'Sovereignty-0ne org', 'pill')); owner.append(node('div', r.visibility + (r.archived ? ' · archived' : ''), 'muted')); tr.append(owner);
      const category = node('td'); category.append(node('span', r.category, r.category === 'UNCLASSIFIED' ? 'unresolved' : '')); if (r.capability_role) category.append(node('div', r.capability_role, 'muted')); if (r.capability_description) category.append(node('div', r.capability_description, 'muted')); tr.append(category);
      const fork = node('td'); fork.append(node('span', 'UNKNOWN', 'pill unresolved')); fork.append(node('div', 'Parent/source not returned by listing', 'muted')); tr.append(fork);
      const integration = node('td'); integration.append(node('span', r.integration_status, 'pill')); integration.append(node('div', r.test_status, 'muted')); tr.append(integration);
      const checkout = node('td'); checkout.append(node('span', r.local_checkout_status, 'pill')); tr.append(checkout);
      root.append(tr);
    });
  }
  function render() { renderStats(); renderRelationships(); renderRows(); }
  async function load() {
    try {
      const response = await fetch('/registry/api/catalog', { method: 'GET', credentials: 'same-origin', cache: 'no-store', headers: { 'Accept': 'application/json' } });
      if (!response.ok) throw new Error('Registry endpoint returned HTTP ' + response.status);
      const data = await response.json();
      if (!data || data.contract !== 'SOVEREIGNTY_REPOSITORY_REGISTRY/1.0' || !Array.isArray(data.repositories)) throw new Error('Registry contract invalid');
      state.repositories = data.repositories;
      const status = el('source-status');
      status.replaceChildren(node('strong', 'Snapshot loaded · ' + data.repositories.length + ' repositories'));
      status.append(node('p', 'Captured: ' + data.generated_at + '. Remote refresh: ' + data.discovery.remote_refresh + '. Local checkout scan: ' + data.discovery.local_checkout_scan + '.', 'muted'));
      status.append(node('p', data.discovery.remote_refresh_reason, 'muted'));
      const categories = Array.from(new Set(state.repositories.map(r => r.category))).sort();
      const select = el('category');
      categories.forEach(category => select.append(node('option', category)));
      render();
    } catch (error) {
      const status = el('source-status');
      status.replaceChildren(node('strong', 'Registry unavailable'));
      status.append(node('p', error.message, 'muted'));
      el('rows').replaceChildren();
      const tr = node('tr'); const td = node('td', 'No data returned. The dashboard will not substitute mock records.', 'empty'); td.colSpan = 6; tr.append(td); el('rows').append(tr);
    }
  }
  el('search').addEventListener('input', event => { state.query = event.target.value; renderRows(); });
  el('ownership').addEventListener('change', event => { state.ownership = event.target.value; renderRows(); });
  el('category').addEventListener('change', event => { state.category = event.target.value; renderRows(); });
  load();
})();