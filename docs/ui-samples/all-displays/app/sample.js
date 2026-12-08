// 样品专用 (不进正式代码): 演示「扫到所有连着的显示器, 能控什么给什么」。
// 地址栏 ?s=menu|full|std|panel|none 决定打开后停在哪个画面; 对比页 ../index.html 用 iframe 一次摆出来。
(function () {
  const S = new URLSearchParams(location.search).get("s") || "menu";

  PATH_NAME.wmi = "系统背光";
  PATH_NAME.none = "HDMI";

  // 一次扫描的结果: 南微机 (USB 小板) / 戴尔 (系统 DDC/CI) / 笔记本内屏 / 插着没应答的 LG。
  // ToDesk、向日葵这类虚拟显示器直接不列。
  const ALL = [
    { id: "rawusb:0x5E:0", backend: "rawusb", address: "0x5E", mon_id: 0, model: "156", description: "JRD UC1190_DVI",
      recommended: true, view: "full", cap: "全部功能" },
    { id: "dxva2:0x6E:1", backend: "dxva2", address: "0x6E", mon_id: 1, model: "std", description: "DELL U2724D",
      recommended: false, view: "std", cap: "能力表 9 项" },
    { id: "wmi:panel:0", backend: "wmi", address: null, mon_id: 0, model: "panel", description: "笔记本内屏",
      recommended: false, view: "panel", cap: "只能调亮度", sub: "AUO 6DA8 · 系统背光" },
    { id: "none:2", backend: "none", address: null, mon_id: 2, model: "none", description: "LG 27UL850",
      recommended: false, view: "none", cap: "无应答", sub: "HDMI · Intel 核显", dead: true },
  ];
  demoBridge.discover_targets = async function () { await sleep(500); return { ok: true, errors: [], targets: ALL }; };
  const conn0 = demoBridge.connect_target.bind(demoBridge);
  demoBridge.connect_target = async function (t) {
    const r = await conn0(Object.assign({}, t, { model: t.model === "panel" ? "std" : t.model }));
    if (t.model === "panel") { this._v[0x10] = [90, 100]; r.versions = { hw: null, sw: null }; }
    if (t.model === "std") { this._v[0x10] = [70, 100]; this._v[0x12] = [75, 100]; }
    return r;
  };

  const subOf = (t) => t.sub || `通过 ${PATH_NAME[t.backend] || t.backend} · ${t.address}`;

  // 菜单: 能控的在上, 控不了的灰着放下面; 每台带一句"能控什么"
  renderMenu = function () {
    const item = (t) => `<button class="m-it${t.dead ? " dead" : ""}" type="button" data-id="${esc(t.id)}">` +
      `${CURRENT && CURRENT.id === t.id ? SVG.tick : ""}` +
      `<span><b>${esc(t.description)}&nbsp;&nbsp;<i class="mcap">${esc(t.cap)}</i></b><small>${esc(subOf(t))}</small></span>` +
      `${t.recommended ? "<em>推荐</em>" : ""}</button>`;
    const live = TARGETS.filter((t) => !t.dead), dead = TARGETS.filter((t) => t.dead);
    let h = '<div class="m-hd">可以控制</div>' + live.map(item).join("");
    if (dead.length) h += '<div class="m-sep"></div><div class="m-hd">连着，但控制不了</div>' + dead.map(item).join("");
    h += `<div class="m-sep"></div><button class="m-it plain" type="button" data-rescan>重新查找显示器</button>`;
    menu.innerHTML = h;
    $$(".m-it[data-id]", menu).forEach((b) => b.addEventListener("click", () => { closeMenu(); selectTarget(b.dataset.id); }));
    $("[data-rescan]", menu).addEventListener("click", () => { closeMenu(); refresh(); });
  };

  renderStatus = function () {
    const st = app.dataset.link, t = CURRENT;
    const path = t ? (t.backend === "wmi" ? "系统背光" : `${PATH_NAME[t.backend] || t.backend} · ${t.address}`) : "";
    $("#dev-path").textContent =
      t && t.dead ? "控制不了 · DDC/CI 无应答"
      : st === "ok" ? `已连接 · ${path}`
      : st === "scan" ? (t ? `正在连接 · ${path}` : "正在查找显示器…")
      : st === "err" ? `连接失败 · ${lastError || "无应答"}`
      : "未找到 · 点名称重新查找";
  };

  const sel0 = selectTarget;
  selectTarget = async function (id) {
    const t = TARGETS.find((x) => x.id === id) || TARGETS[0];
    if (!t) return;
    app.dataset.view = t.view;
    if (t.dead) {
      CURRENT = t;
      app.classList.remove("screen-on");
      $("#dev-name").textContent = t.description;
      $("#dev-fw").textContent = t.sub;
      setLink("none");
      island('<span class="is-ico"><i class="is-dot red"></i></span>无应答');
      log(`连接 ${t.description}`, "6E 51 82 01 10 AC", false, "无应答 (等了 3 次)");
      return;
    }
    await sel0(id);
    if (t.view === "panel") $("#dev-fw").textContent = "AUO 6DA8 · 内置屏";
    if (t.view === "std") {
      $("#dev-fw").textContent = "按显示器自报的能力表";
      SLIDERS.volume.set(40, true);
    }
  };

  MAX.volume = 100;
  SLIDERS.volume = makeSlider("volume", "音量", () => {}, () => {});
  $("#why-rescan").addEventListener("click", () => refresh());
  $$("#caps-tiles .tile").forEach((b) => b.addEventListener("click", () => {
    if (b.dataset.cap === "reset") showAlert({ tone: "red", title: "恢复出厂设置？", msg: "显示器的亮度、色温、输入源等会回到出厂值。",
      buttons: [{ text: "恢复出厂", kind: "danger" }, { text: "取消", cancel: true }] });
  }));

  // 打开后停在指定画面 (给对比页用)
  const want = { full: 0, std: 1, panel: 2, none: 3, menu: 0 }[S];
  const t0 = Date.now();
  const poll = setInterval(async () => {
    if (app.dataset.link !== "ok" || !TARGETS.length) { if (Date.now() - t0 > 8000) clearInterval(poll); return; }
    clearInterval(poll);
    if (want) await selectTarget(TARGETS[want].id);
    else app.dataset.view = "full";
    if (S === "menu") setTimeout(() => $("#dev-pick").click(), 300);
  }, 120);
})();
