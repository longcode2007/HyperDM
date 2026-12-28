(() => {
  const params = new URLSearchParams(location.search);
  const targetUrl = params.get("url") || "";
  const host = params.get("host") || "";
  const score = params.get("score") || "80";
  const brand = params.get("brand") || "";
  let reasons = [];
  try {
    reasons = JSON.parse(params.get("reasons") || "[]");
  } catch {
    reasons = [];
  }

  document.getElementById("blk-url").textContent = targetUrl || host || "(Không rõ URL)";
  if (brand) {
    document.getElementById("blk-title").textContent = `Cảnh báo: Trang này nghi giả mạo "${brand}"!`;
  }
  document.getElementById("blk-score").textContent = `Mức rủi ro: ${score}/100 • Lý do chặn:`;

  const ul = document.getElementById("blk-reasons");
  const list = reasons.length ? reasons : ["Tên miền không chính thống hoặc có dấu hiệu lừa đảo/độc hại."];
  ul.innerHTML = list.map((r) => `<li>${String(r).replace(/[<>&"]/g, (c) => ({ "<": "&lt;", ">": "&gt;", "&": "&amp;", '"': "&quot;" }[c]))}</li>`).join("");

  document.getElementById("btn-go-safe").addEventListener("click", () => {
    if (history.length > 2) history.go(-2);
    else if (history.length > 1) history.back();
    else window.close();
  });

  document.getElementById("btn-close-tab").addEventListener("click", () => {
    window.close();
  });

  function openPrivateDoor(permanent) {
    if (!targetUrl) return;
    chrome.runtime.sendMessage(
      { type: "SAFEGUARD_OPEN_DOOR", url: targetUrl, host, permanent: !!permanent },
      () => {
        location.replace(targetUrl);
      }
    );
  }

  document.getElementById("btn-door-temp").addEventListener("click", () => openPrivateDoor(false));
  document.getElementById("btn-door-trust").addEventListener("click", () => openPrivateDoor(true));
})();
