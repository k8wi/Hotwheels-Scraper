const refreshBtn = document.getElementById("refreshBtn");
const lastUpdatedEl = document.getElementById("lastUpdated");
const errorBox = document.getElementById("errorBox");
const warningsBox = document.getElementById("warningsBox");
const progressPanel = document.getElementById("progressPanel");
const progressList = document.getElementById("progressList");
const eventsSection = document.getElementById("eventsSection");
const eventsList = document.getElementById("eventsList");
const markSeenBtn = document.getElementById("markSeenBtn");
const catalogSection = document.getElementById("catalogSection");

const addressSelect = document.getElementById("addressSelect");
const toggleAddAddrBtn = document.getElementById("toggleAddAddrBtn");
const deleteAddrBtn = document.getElementById("deleteAddrBtn");
const addAddrForm = document.getElementById("addAddrForm");
const addrLabel = document.getElementById("addrLabel");
const addrPincode = document.getElementById("addrPincode");
const addrLine = document.getElementById("addrLine");

const searchInput = document.getElementById("searchInput");
const siteFilter = document.getElementById("siteFilter");
const tierFilter = document.getElementById("tierFilter");
const priceFilter = document.getElementById("priceFilter");
const inStockOnly = document.getElementById("inStockOnly");

let cachedData = null;
let pollTimer = null;
let selectedAddressId = localStorage.getItem("hw_selected_address_id") || "";

function esc(str) {
  return String(str ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function formatPrice(val) {
  if (val === null || val === undefined || Number.isNaN(Number(val))) return "N/A";
  const n = Number(val);
  return Number.isInteger(n) ? `Rs ${n}` : `Rs ${n.toFixed(2)}`;
}

function formatTime(isoStr) {
  if (!isoStr) return "Never";
  const d = new Date(isoStr);
  if (Number.isNaN(d.getTime())) return isoStr;
  return d.toLocaleString();
}

function tierBadge(tier) {
  if (tier === 1) return '<span class="badge badge-tier1">T1</span>';
  if (tier === 3) return '<span class="badge badge-tier3">Fantasy</span>';
  return '<span class="badge badge-tier2">T2</span>';
}

function eventBadge(kind) {
  if (kind === "NEW") return '<span class="badge badge-new">NEW</span>';
  if (kind === "RESTOCK") return '<span class="badge badge-restock">RESTOCK</span>';
  if (kind === "PRICE_DROP") return '<span class="badge badge-drop">PRICE DROP</span>';
  return `<span class="badge badge-oos">${esc(kind)}</span>`;
}

function showError(msg) {
  if (!msg) {
    errorBox.classList.add("hidden");
    errorBox.textContent = "";
    return;
  }
  errorBox.textContent = msg;
  errorBox.classList.remove("hidden");
}

const SITE_LOGOS = {
  firstcry: "https://cdn.fcglcdn.com/brainbees/images/n/fc_logo.png",
  bigbasket: "https://www.bbassets.com/bb2assets/pwa-icons/icons/bb96.png",
  funcorp: "https://www.funcorp.in/cdn/shop/files/funcorp-logo-png-new.png",
  blinkit: "data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 88 28'%3E%3Crect width='88' height='28' rx='6' fill='%23F8CB46'/%3E%3Ctext x='44' y='19' font-family='sans-serif' font-weight='800' font-size='14' text-anchor='middle' fill='%23111827'%3Eblink%3Ctspan fill='%230C831F'%3Eit%3C/tspan%3E%3C/text%3E%3C/svg%3E",
};

function renderSiteLink(site, url) {
  const key = String(site || "").toLowerCase();
  const logoUrl = SITE_LOGOS[key];
  if (logoUrl) {
    return `<a class="site-logo-btn" href="${esc(url)}" target="_blank" rel="noopener" title="Open on ${esc(site)}" aria-label="Open on ${esc(site)}"><img src="${logoUrl}" alt="${esc(site)}" loading="lazy" referrerpolicy="no-referrer" onerror="this.replaceWith(document.createTextNode('${esc(site)}'))" /></a>`;
  }
  return `<a class="btn btn-sm" href="${esc(url)}" target="_blank" rel="noopener">${esc(site || "Open")}</a>`;
}

function renderCard(p, extraBadgeHtml = "") {
  const thumbHtml = p.image_url
    ? `<img src="${esc(p.image_url)}" alt="${esc(p.name)}" loading="lazy" referrerpolicy="no-referrer" />`
    : '<span class="thumb-empty">No img</span>';
  const stockBadge = p.in_stock ? "" : '<span class="badge badge-oos">OOS</span>';
  return `
    <article class="item-card ${p.in_stock ? "" : "oos"}">
      <div class="thumb">
        ${thumbHtml}
        <div class="thumb-badges">
          ${tierBadge(Number(p.tier || 2))}
          ${extraBadgeHtml}
          ${stockBadge}
        </div>
      </div>
      <div class="item-info">
        <div class="item-title" title="${esc(p.name)}">${esc(p.name)}</div>
        <div class="item-meta">
          <span class="price">${formatPrice(p.price)}</span>
          ${renderSiteLink(p.site, p.url)}
        </div>
      </div>
    </article>
  `;
}

function renderAddresses(addresses, activeId) {
  if (!addresses || addresses.length === 0) {
    addressSelect.innerHTML = '<option value="">No addresses yet — add one</option>';
    selectedAddressId = "";
    localStorage.removeItem("hw_selected_address_id");
    deleteAddrBtn.classList.add("hidden");
    addAddrForm.classList.remove("hidden");
    refreshBtn.disabled = true;
    return;
  }

  addressSelect.innerHTML = addresses
    .map(a => `<option value="${esc(a.id)}">${esc(a.label)} (${esc(a.pincode)})</option>`)
    .join("");
  selectedAddressId = activeId || addresses[0].id;
  addressSelect.value = selectedAddressId;
  localStorage.setItem("hw_selected_address_id", selectedAddressId);
  deleteAddrBtn.classList.remove("hidden");
  if (!pollTimer) refreshBtn.disabled = false;
}

function renderProgress(summary) {
  const sites = (summary && summary.sites) || {};
  const entries = Object.entries(sites);
  if (entries.length === 0) {
    progressPanel.classList.add("hidden");
    return;
  }
  progressPanel.classList.remove("hidden");
  progressList.innerHTML = entries
    .map(([site, info]) => `
      <div class="progress-item">
        <strong>${esc(site)}</strong>
        <span>${esc(info.message || info.status || "")}</span>
      </div>
    `)
    .join("");
}

function renderResults() {
  if (!cachedData) return;

  renderAddresses(cachedData.addresses || [], cachedData.address_id);

  if (!cachedData.address_id) {
    lastUpdatedEl.textContent = "Add a delivery address (pincode) to begin";
    warningsBox.classList.add("hidden");
    eventsSection.classList.add("hidden");
    catalogSection.innerHTML = '<div class="panel">Add your delivery pincode above, then tap <strong>Refresh</strong>.</div>';
    return;
  }

  const latestRun = cachedData.latest_run;
  lastUpdatedEl.textContent = `Last updated: ${formatTime(latestRun && (latestRun.finished_at || latestRun.started_at))}`;

  const broken = (cachedData.site_statuses || []).filter(s => Number(s.consecutive_failures) >= 3);
  if (broken.length > 0) {
    warningsBox.classList.remove("hidden");
    warningsBox.innerHTML = broken
      .map(s => `<div><strong>Scraper warning (${esc(s.site)}):</strong> ${s.consecutive_failures} consecutive failures — ${esc(s.last_error || "")}</div>`)
      .join("");
  } else {
    warningsBox.classList.add("hidden");
  }

  const q = searchInput.value.trim().toLowerCase();
  const selectedSite = siteFilter.value;
  const selectedTier = tierFilter.value;
  const selectedPrice = priceFilter.value;
  const onlyStock = inStockOnly.checked;

  function matchesPriceRange(priceVal) {
    if (selectedPrice === "all") return true;
    if (priceVal === null || priceVal === undefined || Number.isNaN(Number(priceVal))) return false;
    const price = Number(priceVal);
    if (selectedPrice === "under_200") return price < 200;
    if (selectedPrice === "200_400") return price >= 200 && price <= 400;
    if (selectedPrice === "400_600") return price > 400 && price <= 600;
    if (selectedPrice === "over_600") return price > 600;
    return true;
  }

  function matchesFilters(p) {
    if (selectedSite !== "all" && p.site !== selectedSite) return false;
    if (selectedTier !== "all" && String(p.tier) !== selectedTier) return false;
    if (onlyStock && !p.in_stock) return false;
    if (!matchesPriceRange(p.price)) return false;
    if (q && !String(p.name || "").toLowerCase().includes(q)) return false;
    return true;
  }

  const events = (cachedData.events || []).filter(ev => {
    const p = ev.products;
    return p && matchesFilters(p);
  });
  if (events.length > 0) {
    eventsSection.classList.remove("hidden");
    eventsList.innerHTML = events
      .map(ev => renderCard(ev.products, eventBadge(ev.kind) + (ev.seen ? "" : ' <span class="badge badge-new">UNSEEN</span>')))
      .join("");
  } else {
    eventsSection.classList.add("hidden");
    eventsList.innerHTML = "";
  }

  const products = (cachedData.products || []).filter(matchesFilters);
  if (products.length === 0) {
    catalogSection.innerHTML = '<div class="panel">No items yet for this address. Tap <strong>Refresh</strong> to scan sites.</div>';
    return;
  }

  const bySite = {};
  for (const p of products) {
    (bySite[p.site] ||= []).push(p);
  }

  catalogSection.innerHTML = Object.entries(bySite)
    .map(([site, items]) => {
      const mainItems = items.filter(p => Number(p.tier) !== 3);
      const fantasyItems = items.filter(p => Number(p.tier) === 3);
      const fantasyHtml = fantasyItems.length > 0
        ? `
          <details class="fantasy-group">
            <summary>Fantasy castings (${fantasyItems.length})</summary>
            <div class="list">${fantasyItems.map(p => renderCard(p)).join("")}</div>
          </details>
        `
        : "";
      return `
        <div class="section-head">
          <h2>${esc(site.toUpperCase())} (${items.length})</h2>
        </div>
        <div class="list">${mainItems.map(p => renderCard(p)).join("")}</div>
        ${fantasyHtml}
      `;
    })
    .join("");
}

async function fetchResults(addrId = selectedAddressId) {
  showError("");
  const query = addrId ? `?address_id=${encodeURIComponent(addrId)}` : "";
  const resp = await fetch(`/results${query}`);
  if (resp.status === 401) {
    window.location.reload();
    return;
  }
  const data = await resp.json();
  if (!resp.ok) {
    if (resp.status === 404 && addrId) {
      selectedAddressId = "";
      localStorage.removeItem("hw_selected_address_id");
      return fetchResults("");
    }
    showError(data.detail || "Failed to load results.");
    return;
  }
  cachedData = data;
  renderResults();
  if (data.latest_run && data.latest_run.status === "running") {
    startPolling(data.latest_run.id);
  }
}

function startPolling(runId) {
  if (pollTimer) clearInterval(pollTimer);
  refreshBtn.disabled = true;
  refreshBtn.textContent = "Refreshing...";
  let pollAttempts = 0;

  const pollOnce = async () => {
    pollAttempts += 1;
    if (pollAttempts > 75) {
      clearInterval(pollTimer);
      pollTimer = null;
      refreshBtn.disabled = false;
      refreshBtn.textContent = "Refresh";
      showError("Refresh is taking longer than expected. Tap Refresh to check again.");
      return;
    }
    try {
      const resp = await fetch(`/status/${runId}`);
      if (!resp.ok) return;
      const run = await resp.json();
      renderProgress(run.summary);
      if (run.status !== "running") {
        clearInterval(pollTimer);
        pollTimer = null;
        refreshBtn.disabled = false;
        refreshBtn.textContent = "Refresh";
        await fetchResults(selectedAddressId);
      }
    } catch (_) {}
  };

  pollOnce();
  pollTimer = setInterval(pollOnce, 2500);
}

addressSelect?.addEventListener("change", () => {
  selectedAddressId = addressSelect.value;
  if (selectedAddressId) {
    localStorage.setItem("hw_selected_address_id", selectedAddressId);
  }
  fetchResults(selectedAddressId);
});

toggleAddAddrBtn?.addEventListener("click", () => {
  addAddrForm.classList.toggle("hidden");
});

addAddrForm?.addEventListener("submit", async (e) => {
  e.preventDefault();
  showError("");
  const resp = await fetch("/addresses", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      label: addrLabel.value.trim(),
      pincode: addrPincode.value.trim(),
      address_line: addrLine.value.trim() || null,
    }),
  });
  const data = await resp.json();
  if (!resp.ok) {
    showError(data.detail || "Could not save address.");
    return;
  }
  addrLabel.value = "";
  addrPincode.value = "";
  addrLine.value = "";
  addAddrForm.classList.add("hidden");
  selectedAddressId = data.address.id;
  localStorage.setItem("hw_selected_address_id", selectedAddressId);
  await fetchResults(selectedAddressId);
});

deleteAddrBtn?.addEventListener("click", async () => {
  if (!selectedAddressId) return;
  if (!confirm("Delete this address and its scraped history?")) return;
  const resp = await fetch(`/addresses/${encodeURIComponent(selectedAddressId)}`, {
    method: "DELETE",
  });
  if (resp.ok) {
    selectedAddressId = "";
    localStorage.removeItem("hw_selected_address_id");
    await fetchResults("");
  }
});

refreshBtn?.addEventListener("click", async () => {
  if (!selectedAddressId) {
    showError("Please add an address first.");
    return;
  }
  showError("");
  refreshBtn.disabled = true;
  refreshBtn.textContent = "Starting...";
  try {
    const resp = await fetch("/refresh", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ address_id: selectedAddressId }),
    });
    const data = await resp.json();
    if (!resp.ok) {
      showError(data.detail || "Refresh could not start.");
      refreshBtn.disabled = false;
      refreshBtn.textContent = "Refresh";
      return;
    }
    startPolling(data.run_id);
  } catch (err) {
    showError("Network error while starting refresh.");
    refreshBtn.disabled = false;
    refreshBtn.textContent = "Refresh";
  }
});

markSeenBtn?.addEventListener("click", async () => {
  if (!selectedAddressId) return;
  const resp = await fetch("/events/mark-seen", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ address_id: selectedAddressId }),
  });
  if (resp.ok) {
    await fetchResults(selectedAddressId);
  }
});

searchInput?.addEventListener("input", renderResults);
siteFilter?.addEventListener("change", renderResults);
tierFilter?.addEventListener("change", renderResults);
priceFilter?.addEventListener("change", renderResults);
inStockOnly?.addEventListener("change", renderResults);

if (refreshBtn) {
  fetchResults(selectedAddressId);
}
