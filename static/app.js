let currentCampaignId = null;
let currentPosts = [];
let platformFilter = "all";
let milestoneChart = null;

function fmtNum(n) {
  if (n === null || n === undefined || isNaN(n)) return "—";
  return Number(n).toLocaleString("vi-VN");
}

function fmtVnd(n) {
  if (!n || isNaN(n)) return "0 đ";
  return Number(Math.round(n)).toLocaleString("vi-VN") + " đ";
}

function showToast(msg, duration = 3500) {
  const el = document.getElementById("toast");
  el.textContent = msg;
  el.classList.add("show");
  setTimeout(() => el.classList.remove("show"), duration);
}

async function api(url, options = {}) {
  const res = await fetch(url, {
    headers: { "Content-Type": "application/json" },
    ...options,
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    throw new Error(data.detail || `Lỗi HTTP ${res.status}`);
  }
  return data;
}

async function loadConfig() {
  const cfg = await api("/api/config");
  const badge = document.getElementById("tokenBadge");
  const apiText = cfg.has_apify_token
    ? "✓ Apify API: TikTok • FB • IG"
    : "✓ TikTok Free API (TikWM) sẵn sàng";
  const dbText = cfg.is_persistent_db
    ? "✓ Lưu vĩnh viễn (PostgreSQL)"
    : "⚠ SQLite tạm (gắn DATABASE_URL để lưu vĩnh viễn)";
  badge.className = cfg.is_persistent_db ? "token-badge ok" : "token-badge warn";
  badge.innerHTML = `<div>${apiText}</div><div style="margin-top:4px;">${dbText}</div>`;
}

async function loadCampaigns(selectId = null) {
  const { campaigns } = await api("/api/campaigns");
  const listEl = document.getElementById("campaignList");
  listEl.innerHTML = "";

  if (!campaigns.length) {
    listEl.innerHTML = `<div class="muted" style="padding:8px;">Chưa có dự án nào.</div>`;
    document.getElementById("emptyMain").style.display = "block";
    document.getElementById("dashboardContent").style.display = "none";
    currentCampaignId = null;
    localStorage.removeItem("koc_last_campaign_id");
    return;
  }

  const savedId = Number(localStorage.getItem("koc_last_campaign_id") || 0);
  const targetId = selectId || currentCampaignId || savedId || campaigns[0].id;
  const exists = campaigns.some((c) => c.id === targetId);
  currentCampaignId = exists ? targetId : campaigns[0].id;
  localStorage.setItem("koc_last_campaign_id", String(currentCampaignId));

  campaigns.forEach((c) => {
    const div = document.createElement("div");
    div.className = `campaign-item ${c.id === currentCampaignId ? "active" : ""}`;
    div.onclick = () => selectCampaign(c.id);
    div.innerHTML = `
      <div class="title">${escapeHtml(c.name)}</div>
      <div class="meta">${c.post_count} bài • ${fmtNum(c.total_views)} views</div>
    `;
    listEl.appendChild(div);
  });

  await loadDashboard(currentCampaignId);
}

async function selectCampaign(id) {
  currentCampaignId = id;
  await loadCampaigns(id);
}

async function loadDashboard(campaignId) {
  const { campaign, summary, posts } = await api(`/api/campaigns/${campaignId}/dashboard`);
  currentPosts = posts;

  document.getElementById("emptyMain").style.display = "none";
  document.getElementById("dashboardContent").style.display = "block";

  document.getElementById("campTitle").textContent = campaign.name;
  document.getElementById("campDesc").textContent = campaign.description || "Quản lý hiệu quả KOC đa nền tảng";

  // Main KPIs
  document.getElementById("kpiViews").textContent = fmtNum(summary.total_views);
  document.getElementById("kpiPosts").textContent = `${summary.post_count} bài đăng`;
  document.getElementById("kpiEng").textContent = fmtNum(summary.total_engagement);
  document.getElementById("kpiEr").textContent = `Avg ER: ${summary.avg_er_percent}%`;
  document.getElementById("kpiCost").textContent = fmtVnd(summary.total_cost_vnd);
  document.getElementById("kpiBreakdown").textContent =
    `❤ ${fmtNum(summary.total_likes)} • 💬 ${fmtNum(summary.total_comments)} • ↗ ${fmtNum(summary.total_shares)}`;
  document.getElementById("kpiCpm").textContent = fmtVnd(summary.blended_cpm_vnd);
  document.getElementById("kpiSnapshots").textContent =
    `Đã chốt D+3: ${summary.d3_locked_count}/${summary.post_count} • D+7: ${summary.d7_locked_count}/${summary.post_count}`;

  renderPlatforms(summary.by_platform);
  renderChart(summary);
  renderTable();
}

function renderPlatforms(byPlat) {
  const labels = {
    tiktok: { name: "TikTok", cls: "plat-tiktok" },
    facebook: { name: "Facebook", cls: "plat-facebook" },
    instagram: { name: "Instagram", cls: "plat-instagram" },
  };
  const grid = document.getElementById("platformGrid");
  grid.innerHTML = Object.entries(labels)
    .map(([key, info]) => {
      const p = byPlat[key] || { posts: 0, views: 0, cpm_vnd: 0 };
      return `
        <div class="plat-box">
          <div class="plat-name ${info.cls}">${info.name} (${p.posts} bài)</div>
          <div class="plat-num">${fmtNum(p.views)}</div>
          <div class="plat-sub">CPM: ${fmtVnd(p.cpm_vnd)}</div>
        </div>
      `;
    })
    .join("");
}

function renderChart(summary) {
  const ctx = document.getElementById("milestoneChart");
  if (milestoneChart) milestoneChart.destroy();

  milestoneChart = new Chart(ctx, {
    type: "bar",
    data: {
      labels: ["Mốc D+3", "Mốc D+7", "Hiện tại (Total)"],
      datasets: [
        {
          label: "Total Views",
          data: [summary.d3_views_total, summary.d7_views_total, summary.total_views],
          backgroundColor: ["#D3968C", "#A96A66", "#6E4A46"],
          borderRadius: 6,
        },
        {
          label: "Total Engagement",
          data: [summary.d3_eng_total, summary.d7_eng_total, summary.total_engagement],
          backgroundColor: ["#C67F7A", "#8F5B56", "#4E3A36"],
          borderRadius: 6,
        },
      ],
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      plugins: {
        legend: { labels: { color: "#4E3A36", font: { size: 11 } } },
      },
      scales: {
        x: { ticks: { color: "#6E4A46" }, grid: { display: false } },
        y: { ticks: { color: "#8F5B56" }, grid: { color: "rgba(143,91,86,0.12)" } },
      },
    },
  });
}

function setPlatformFilter(plat, btn) {
  platformFilter = plat;
  document.querySelectorAll(".pill").forEach((b) => b.classList.remove("active"));
  btn.classList.add("active");
  renderTable();
}

function renderTable() {
  const tbody = document.getElementById("postsTbody");
  const filtered =
    platformFilter === "all"
      ? currentPosts
      : currentPosts.filter((p) => p.platform === platformFilter);

  if (!filtered.length) {
    tbody.innerHTML = `<tr><td colspan="8" style="text-align:center;color:#8F5B56;padding:24px;">Chưa có bài đăng nào. Hãy dán link TikTok / Facebook / Instagram ở khung trên!</td></tr>`;
    return;
  }

  tbody.innerHTML = filtered
    .map((p) => {
      const badgeCls = `badge-${p.platform}`;
      const pubDate = p.published_at ? p.published_at.slice(0, 10) : "Chưa rõ";
      const ageTxt = p.age_days !== null ? ` (D+${Math.floor(p.age_days)})` : "";

      const d3Cell =
        p.d3_views !== null
          ? `<div><b>${fmtNum(p.d3_views)}</b> views</div>
             <div class="muted">Eng: ${fmtNum(p.d3_engagement)}</div>
             <div class="muted">CPM: ${p.d3_cpm_vnd ? fmtVnd(p.d3_cpm_vnd) : "—"}</div>`
          : `<div class="muted">Chưa chốt</div>
             <button class="btn-secondary btn-xs" style="margin-top:4px;" onclick="lockMilestone(${p.id}, 'd3')">Chốt D+3</button>`;

      const d7Cell =
        p.d7_views !== null
          ? `<div><b>${fmtNum(p.d7_views)}</b> views</div>
             <div class="muted">Eng: ${fmtNum(p.d7_engagement)}</div>
             <div class="muted">CPM: ${p.d7_cpm_vnd ? fmtVnd(p.d7_cpm_vnd) : "—"}</div>`
          : `<div class="muted">Chưa chốt</div>
             <button class="btn-secondary btn-xs" style="margin-top:4px;" onclick="lockMilestone(${p.id}, 'd7')">Chốt D+7</button>`;

      const growthCell =
        p.growth_views_pct !== null
          ? `<span class="growth-pos">+${p.growth_views_pct}%</span><div class="muted">views</div>`
          : `<span class="muted">—</span>`;

      const errHtml = p.sync_error
        ? `<div style="color:#B84A4A;font-size:11px;margin-top:3px;">⚠ ${escapeHtml(p.sync_error.slice(0, 70))}</div>`
        : "";

      return `
        <tr>
          <td><span class="badge ${badgeCls}">${p.platform.toUpperCase()}</span></td>
          <td>
            <div><b>${escapeHtml(p.koc_name || p.koc_handle || "KOC chưa có tên")}</b></div>
            <a class="koc-link" href="${escapeHtml(p.url)}" target="_blank" rel="noopener">Mở bài đăng ↗</a>
            <div class="muted">Đăng: ${pubDate}${ageTxt}</div>
            ${errHtml}
          </td>
          <td>
            <div><b>${fmtVnd(p.cost_vnd)}</b></div>
            <div class="muted">CPM: ${fmtVnd(p.cpm_vnd)}</div>
          </td>
          <td>
            <div><b>${fmtNum(p.views)}</b> views</div>
            <div class="muted">Eng: ${fmtNum(p.total_engagement)} (${p.er_percent}%)</div>
            <div class="muted">❤ ${fmtNum(p.likes)} • 💬 ${fmtNum(p.comments)} • ↗ ${fmtNum(p.shares)}</div>
          </td>
          <td>${d3Cell}</td>
          <td>${d7Cell}</td>
          <td>${growthCell}</td>
          <td>
            <div style="display:flex;flex-direction:column;gap:4px;">
              <button class="btn-secondary btn-xs" onclick="syncPost(${p.id})">↻ Sync</button>
              <button class="btn-secondary btn-xs" onclick="openEditModal(${p.id})">✎ Sửa</button>
              <button class="btn-danger btn-xs" onclick="deletePost(${p.id})">Xóa</button>
            </div>
          </td>
        </tr>
      `;
    })
    .join("");
}

async function addPosts() {
  if (!currentCampaignId) return;
  const rawText = document.getElementById("pasteLinks").value.trim();
  if (!rawText) {
    showToast("Vui lòng dán ít nhất 1 link bài đăng!");
    return;
  }
  const defaultCost = Number(document.getElementById("defaultCost").value || 0);

  const items = rawText
    .split(/\r?\n/)
    .map((line) => line.trim())
    .filter(Boolean)
    .map((line) => {
      const parts = line.split("|").map((s) => s.trim());
      return {
        url: parts[0],
        cost_vnd: parts[1] ? Number(parts[1].replace(/[^\d.]/g, "")) : defaultCost,
      };
    });

  const btn = document.getElementById("addPostsBtn");
  btn.disabled = true;
  btn.textContent = "Đang kéo dữ liệu...";
  try {
    await api(`/api/campaigns/${currentCampaignId}/posts`, {
      method: "POST",
      body: JSON.stringify({ items, fetch_now: true }),
    });
    document.getElementById("pasteLinks").value = "";
    showToast(`Đã thêm ${items.length} bài đăng!`);
    await loadCampaigns(currentCampaignId);
  } catch (err) {
    showToast("Lỗi: " + err.message);
  } finally {
    btn.disabled = false;
    btn.textContent = "+ Thêm & Kéo dữ liệu";
  }
}

async function syncPost(postId) {
  showToast("Đang cập nhật dữ liệu từ Apify...");
  try {
    await api(`/api/posts/${postId}/sync`, { method: "POST" });
    showToast("Đã cập nhật bài đăng!");
    await loadCampaigns(currentCampaignId);
  } catch (err) {
    showToast("Lỗi đồng bộ: " + err.message, 5000);
    await loadCampaigns(currentCampaignId);
  }
}

async function syncAllPosts() {
  if (!currentCampaignId) return;
  const btn = document.getElementById("syncAllBtn");
  btn.disabled = true;
  btn.textContent = "Đang đồng bộ...";
  try {
    const res = await api(`/api/campaigns/${currentCampaignId}/sync`, { method: "POST" });
    showToast(`Hoàn tất! Thành công: ${res.synced}, Lỗi: ${res.errors}`);
    await loadCampaigns(currentCampaignId);
  } catch (err) {
    showToast("Lỗi: " + err.message, 5000);
  } finally {
    btn.disabled = false;
    btn.textContent = "↻ Cập nhật tất cả (Apify)";
  }
}

async function lockMilestone(postId, milestone) {
  try {
    await api(`/api/posts/${postId}/snapshot/${milestone}`, { method: "POST" });
    showToast(`Đã chốt số liệu mốc ${milestone.toUpperCase()}!`);
    await loadDashboard(currentCampaignId);
  } catch (err) {
    showToast("Lỗi: " + err.message);
  }
}

async function deletePost(postId) {
  if (!confirm("Xóa bài đăng này khỏi dự án?")) return;
  await api(`/api/posts/${postId}`, { method: "DELETE" });
  showToast("Đã xóa bài đăng.");
  await loadCampaigns(currentCampaignId);
}

function exportExcel() {
  if (!currentCampaignId) return;
  window.location.href = `/api/campaigns/${currentCampaignId}/export`;
}

// Campaign Modal
function openCampaignModal() {
  document.getElementById("newCampName").value = "";
  document.getElementById("newCampDesc").value = "";
  document.getElementById("newCampBudget").value = "0";
  document.getElementById("campaignModal").classList.add("open");
}

function closeCampaignModal() {
  document.getElementById("campaignModal").classList.remove("open");
}

async function submitCampaign() {
  const name = document.getElementById("newCampName").value.trim();
  if (!name) return showToast("Vui lòng nhập tên dự án!");
  const description = document.getElementById("newCampDesc").value.trim();
  const budget_vnd = Number(document.getElementById("newCampBudget").value || 0);

  const { campaign } = await api("/api/campaigns", {
    method: "POST",
    body: JSON.stringify({ name, description, budget_vnd }),
  });
  closeCampaignModal();
  showToast("Đã tạo dự án mới!");
  await loadCampaigns(campaign.id);
}

async function deleteCurrentCampaign() {
  if (!currentCampaignId) return;
  if (!confirm("Xóa toàn bộ dự án và các bài đăng bên trong?")) return;
  await api(`/api/campaigns/${currentCampaignId}`, { method: "DELETE" });
  currentCampaignId = null;
  showToast("Đã xóa dự án.");
  await loadCampaigns();
}

async function createDemoCampaign() {
  const { campaign } = await api("/api/demo", { method: "POST" });
  showToast("Đã tạo dự án mẫu TikTok + FB + IG!");
  await loadCampaigns(campaign.id);
}

// Edit Post Modal
function openEditModal(postId) {
  const p = currentPosts.find((x) => x.id === postId);
  if (!p) return;
  document.getElementById("editPostId").value = p.id;
  document.getElementById("editKocName").value = p.koc_name || "";
  document.getElementById("editCost").value = p.cost_vnd || 0;
  document.getElementById("editPubDate").value = p.published_at ? p.published_at.slice(0, 10) : "";
  document.getElementById("editViews").value = p.views || 0;
  document.getElementById("editLikes").value = p.likes || 0;
  document.getElementById("editComments").value = p.comments || 0;
  document.getElementById("editShares").value = p.shares || 0;
  document.getElementById("editSaves").value = p.saves || 0;
  document.getElementById("editModal").classList.add("open");
}

function closeEditModal() {
  document.getElementById("editModal").classList.remove("open");
}

async function submitEditPost() {
  const postId = document.getElementById("editPostId").value;
  const pubDate = document.getElementById("editPubDate").value;
  const payload = {
    koc_name: document.getElementById("editKocName").value.trim(),
    cost_vnd: Number(document.getElementById("editCost").value || 0),
    published_at: pubDate ? `${pubDate}T00:00:00+00:00` : "",
    views: Number(document.getElementById("editViews").value || 0),
    likes: Number(document.getElementById("editLikes").value || 0),
    comments: Number(document.getElementById("editComments").value || 0),
    shares: Number(document.getElementById("editShares").value || 0),
    saves: Number(document.getElementById("editSaves").value || 0),
  };
  await api(`/api/posts/${postId}`, {
    method: "PATCH",
    body: JSON.stringify(payload),
  });
  closeEditModal();
  showToast("Đã cập nhật bài đăng!");
  await loadCampaigns(currentCampaignId);
}

function escapeHtml(str) {
  return String(str || "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

// Init
(async () => {
  await loadConfig();
  await loadCampaigns();
})();
