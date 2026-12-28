/**
 * HyperShield SafeGuard — Local Phishing, Brand-Spoofing & Malicious URL Inspector (v2.6.0)
 * Shared by both background.js (Service Worker) and content scripts (adblock.js / popup.js).
 * 100% local heuristics (<2ms), zero cloud telemetry, zero false positives on official domains.
 */
(() => {
  const OFFICIAL_BRANDS = [
    // Social Media
    { brand: "Facebook", keys: ["facebook", "fbcdn", "faceb00k", "fb-security", "meta-verify"], domains: ["facebook.com", "fb.com", "fb.watch", "messenger.com", "meta.com"] },
    { brand: "TikTok", keys: ["tiktok", "tikt0k", "douyin"], domains: ["tiktok.com", "tiktokv.com", "douyin.com"] },
    { brand: "YouTube", keys: ["youtube", "youtub3"], domains: ["youtube.com", "youtu.be", "googlevideo.com"] },
    { brand: "Instagram", keys: ["instagram", "instagr4m"], domains: ["instagram.com", "threads.net", "threads.com"] },
    { brand: "Zalo", keys: ["zalo", "zalopay"], domains: ["zalo.me", "zalo.vn", "zaloapp.com", "zalopay.vn", "zing.vn"] },
    { brand: "Telegram", keys: ["telegram"], domains: ["telegram.org", "t.me", "telegram.me"] },
    // Vietnamese Banks & Finance
    { brand: "Vietcombank", keys: ["vietcombank", "vcbdigibank", "vietc0mbank"], domains: ["vietcombank.com.vn"] },
    { brand: "Techcombank", keys: ["techcombank", "tcb-bank"], domains: ["techcombank.com", "techcombank.com.vn"] },
    { brand: "MB Bank", keys: ["mbbank", "mb-bank"], domains: ["mbbank.com.vn"] },
    { brand: "BIDV", keys: ["bidv", "smartbanking-bidv"], domains: ["bidv.com.vn"] },
    { brand: "VietinBank", keys: ["vietinbank", "ipay-vietin"], domains: ["vietinbank.vn"] },
    { brand: "ACB", keys: ["acbbank", "acb-one"], domains: ["acb.com.vn"] },
    { brand: "VPBank", keys: ["vpbank", "vpbankneo"], domains: ["vpbank.com.vn"] },
    { brand: "TPBank", keys: ["tpbank"], domains: ["tpb.vn", "tpbank.vn"] },
    { brand: "Agribank", keys: ["agribank"], domains: ["agribank.com.vn"] },
    { brand: "Sacombank", keys: ["sacombank"], domains: ["sacombank.com.vn"] },
    { brand: "VIB", keys: ["vibbank", "myvib"], domains: ["vib.com.vn"] },
    { brand: "HDBank", keys: ["hdbank"], domains: ["hdbank.com.vn"] },
    { brand: "MoMo", keys: ["momo", "vimomo"], domains: ["momo.vn", "mservice.com.vn"] },
    { brand: "VNPay", keys: ["vnpay"], domains: ["vnpay.vn", "vnpayment.vn"] },
    { brand: "Viettel Money", keys: ["viettelpay", "viettelmoney"], domains: ["viettelmoney.vn", "viettel.vn", "vietteltelecom.vn"] },
    // Vietnamese Government & E-Commerce
    { brand: "Dịch vụ công / VNeID", keys: ["vneid", "dichvucong", "thuedientu", "baohiemxahoi", "canhsatgiaothong", "bocongan"], domains: ["gov.vn", "dichvucong.gov.vn", "vneid.gov.vn", "gdt.gov.vn", "baohiemxahoi.gov.vn"] },
    { brand: "Shopee", keys: ["shopee", "sh0pee"], domains: ["shopee.vn", "shopee.com", "shopeepay.vn"] },
    { brand: "Lazada", keys: ["lazada"], domains: ["lazada.vn", "lazada.com"] },
    { brand: "Tiki", keys: ["tikivn"], domains: ["tiki.vn"] },
    { brand: "Garena", keys: ["garena", "napthe-garena", "ff-garena"], domains: ["garena.vn", "garena.com", "napthe.vn"] },
    // Global Tech & Finance
    { brand: "Google", keys: ["google", "g00gle", "gmail-verify"], domains: ["google.com", "google.com.vn", "googleapis.com", "googleusercontent.com", "gstatic.com", "gmail.com", "withgoogle.com"] },
    { brand: "Apple / iCloud", keys: ["appleid", "icloud", "app1e"], domains: ["apple.com", "icloud.com"] },
    { brand: "Microsoft", keys: ["microsoft", "micr0soft", "office365-verify"], domains: ["microsoft.com", "live.com", "office.com", "outlook.com", "microsoftonline.com", "windows.com", "bing.com"] },
    { brand: "PayPal", keys: ["paypal", "paypa1"], domains: ["paypal.com", "paypal.me"] },
    { brand: "GitHub", keys: ["github"], domains: ["github.com", "github.io", "githubusercontent.com"] },
    { brand: "Binance", keys: ["binance"], domains: ["binance.com", "binance.us"] },
    { brand: "Steam", keys: ["steampowered", "steamcommunity", "steamcornmunity"], domains: ["steampowered.com", "steamcommunity.com"] },
    { brand: "Netflix", keys: ["netflix", "netf1ix"], domains: ["netflix.com"] },
  ];

  // Always-safe trusted domains (dev/docs/major platforms)
  const EXTRA_SAFE_DOMAINS = [
    "localhost", "127.0.0.1", "wikipedia.org", "reddit.com", "redd.it", "x.com", "twitter.com",
    "pinterest.com", "pin.it", "vimeo.com", "dailymotion.com", "bilibili.com", "soundcloud.com",
    "twitch.tv", "discord.com", "discord.gg", "linkedin.com", "stackoverflow.com", "npmjs.com",
    "pypi.org", "python.org", "mozilla.org", "cloudflare.com", "dropbox.com", "mediafire.com",
    "huggingface.co", "gitlab.com", "sourceforge.net", "vnexpress.net", "tuoitre.vn", "thanhnien.vn",
    "dantri.com.vn", "vietnamnet.vn", "kenh14.vn", "cafef.vn", "genk.vn", "tinhte.vn", "cellphones.com.vn",
    "thegioididong.com", "fptshop.com.vn", "digiagent.vn", "openai.com", "chatgpt.com", "claude.ai",
  ];

  const RISKY_TLDS = new Set([
    "tk", "ml", "ga", "cf", "gq", "xyz", "top", "click", "loan", "buzz", "vip", "icu",
    "cfd", "sbs", "cyou", "cam", "rest", "bar", "fit", "work", "pw", "cc", "xin", "monster",
    "quest", "beauty", "hair", "makeup", "autos", "boats", "mom", "zip", "mov",
  ]);

  const PHISHING_KEYWORDS_RE = /(verify|xac-?thuc|xac-?minh|cap-?nhat|dang-?nhap|login|signin|account-?lock|khoa-?tai-?khoan|security-?check|confirm|trung-?thuong|nhan-?qua|nhan-?tien|tang-?qua|gift-?free|nap-?the|mien-?phi|ho-?tro|cskh|tuyen-?dung|cong-?tac-?vien|viec-?lam-?online|kyc|otp|support-?center|appeal|violation|copyright-?notice)/i;

  const GAMBLING_SCAM_RE = /(?:^|[.-])(kubet|sunwin|go88|hitclub|b52club|rikvip|win79|shbet|jun88|hi88|f8bet|789bet|new88|mb66|qq88|uu88|okvip|ae888|sv388|w88|fb88|m88|fun88|188bet|bk8|vn88|taixiu|tai-xiu|nohu|no-hu|nhacai|nha-cai|xocdia|xoc-dia|lode88|socvip|manclub|zowin|iwin|vip79|sonclub|gemwin|bay789|net88|debet|five88|red88|sin88|uk88|luck8|mu88|qh88|sodo66|tk88|ee88|v9bet|k8cc|bet88|bong88|s666|hello88|king88|rr88|nohu90|j88|pg88|8kbet|33win|99ok|77win|abc8|u888|k9win|da88|tx88|vb88|may88|zo88)(?:\d{0,4}[a-z]{0,4})(?:[.-]|$)/i;

  const MALWARE_EXT_RE = /\.(apk|exe|msi|scr|bat|cmd|vbs|ps1|hta|jar|lnk|pif|com)(?:[?#]|$)/i;

  function hostMatches(host, domain) {
    return host === domain || host.endsWith("." + domain);
  }

  function isOfficialDomain(host) {
    for (const d of EXTRA_SAFE_DOMAINS) {
      if (hostMatches(host, d)) return true;
    }
    for (const b of OFFICIAL_BRANDS) {
      if (b.domains.some((d) => hostMatches(host, d))) return true;
    }
    return false;
  }

  function getRootLabel(host) {
    const parts = host.split(".").filter(Boolean);
    if (parts.length < 2) return host;
    // Handle .com.vn / .gov.vn / .co.uk
    const last2 = parts.slice(-2).join(".");
    if (/^(?:com|net|org|edu|gov|co)\.[a-z]{2}$/.test(last2) && parts.length >= 3) {
      return parts[parts.length - 3];
    }
    return parts[parts.length - 2];
  }

  function levenshtein(a, b) {
    if (a === b) return 0;
    if (!a.length) return b.length;
    if (!b.length) return a.length;
    if (Math.abs(a.length - b.length) > 2) return 3;
    const prev = Array.from({ length: b.length + 1 }, (_, i) => i);
    for (let i = 1; i <= a.length; i++) {
      let cur = [i];
      for (let j = 1; j <= b.length; j++) {
        const cost = a[i - 1] === b[j - 1] ? 0 : 1;
        cur[j] = Math.min(cur[j - 1] + 1, prev[j] + 1, prev[j - 1] + cost);
      }
      for (let j = 0; j <= b.length; j++) prev[j] = cur[j];
    }
    return prev[b.length];
  }

  /**
   * Unwrap social media outbound redirectors (Facebook l.php, YouTube redirect, Instagram l.instagram.com)
   * so we inspect the REAL destination URL, not facebook.com!
   */
  function unwrapSocialRedirect(rawUrl) {
    try {
      const u = new URL(rawUrl);
      const h = u.hostname.toLowerCase();
      if ((h === "l.facebook.com" || h === "lm.facebook.com" || h === "l.instagram.com") && u.searchParams.get("u")) {
        return u.searchParams.get("u");
      }
      if (h.endsWith("youtube.com") && u.pathname === "/redirect" && u.searchParams.get("q")) {
        return u.searchParams.get("q");
      }
      if (h.endsWith("tiktok.com") && u.pathname.includes("/link/") && u.searchParams.get("target")) {
        return u.searchParams.get("target");
      }
      return rawUrl;
    } catch {
      return rawUrl;
    }
  }

  function isLocalOrPrivateHost(host) {
    return (
      host === "localhost" ||
      host === "127.0.0.1" ||
      host.startsWith("192.168.") ||
      host.startsWith("10.") ||
      /^172\.(1[6-9]|2\d|3[0-1])\./.test(host)
    );
  }

  /**
   * Inspect any URL and return structured security verdict:
   * { url, finalUrl, host, level: "safe" | "official" | "warn" | "danger", score: 0..100, reasons: string[], matchedBrand: string|null }
   */
  function inspectUrl(rawUrl, opts = {}) {
    const fallback = { url: rawUrl || "", finalUrl: rawUrl || "", host: "", level: "safe", score: 0, reasons: [], matchedBrand: null };
    if (!rawUrl || typeof rawUrl !== "string") return fallback;
    const unwrapped = unwrapSocialRedirect(rawUrl.trim());
    let u;
    try {
      u = new URL(unwrapped.startsWith("http") ? unwrapped : `https://${unwrapped}`);
    } catch {
      return fallback;
    }
    if (!["http:", "https:"].includes(u.protocol)) return fallback;

    const host = u.hostname.toLowerCase().replace(/^www\./, "");
    if (!host || isLocalOrPrivateHost(host)) {
      return { url: rawUrl, finalUrl: u.toString(), host, level: "official", score: 0, reasons: ["Địa chỉ cục bộ an toàn"], matchedBrand: null };
    }

    // Check custom user blocklist first
    const customBlocked = Array.isArray(opts.customBlocked) ? opts.customBlocked : [];
    if (customBlocked.some((d) => {
      const c = String(d || "").toLowerCase().replace(/^www\./, "").trim();
      return c && hostMatches(host, c);
    })) {
      return {
        url: rawUrl,
        finalUrl: u.toString(),
        host,
        level: "danger",
        score: 95,
        reasons: ["Tên miền nằm trong danh sách chặn thủ công của bạn"],
        matchedBrand: null,
      };
    }

    // Authentic official brand / verified domain check
    if (isOfficialDomain(host)) {
      return {
        url: rawUrl,
        finalUrl: u.toString(),
        host,
        level: "official",
        score: 0,
        reasons: ["Tên miền chính thống đã xác thực"],
        matchedBrand: null,
      };
    }

    let score = 0;
    const reasons = [];
    let matchedBrand = null;
    const fullLower = (host + u.pathname + u.search).toLowerCase();
    const parts = host.split(".");
    const tld = parts[parts.length - 1] || "";
    const rootLabel = getRootLabel(host);
    const hasRiskyTld = RISKY_TLDS.has(tld);

    // 1. Punycode / Homograph IDN spoofing (xn--)
    if (host.includes("xn--")) {
      score += 55;
      reasons.push("Tên miền mã hóa Punycode (xn--) — thường dùng để giả mạo ký tự thương hiệu");
    }

    // 2. `@` credential / URL spoofing trick
    if (u.username || rawUrl.includes("@") && /https?:\/\/[^/]*@/i.test(unwrapped)) {
      score += 75;
      reasons.push("URL chứa ký tự '@' đánh lừa tên miền hiển thị (kỹ thuật lừa đảo phổ biến)");
    }

    // 3. Raw public IP address
    if (/^\d{1,3}(?:\.\d{1,3}){3}$/.test(host)) {
      score += 65;
      reasons.push("Truy cập trực tiếp bằng địa chỉ IP thay vì tên miền chính thống");
    }

    // 4. Gambling / Betting / Scam Spam Links (especially rampant on Vietnamese Social Media!)
    if (GAMBLING_SCAM_RE.test(host) || (opts.fromSocial && GAMBLING_SCAM_RE.test(u.pathname))) {
      score += 85;
      reasons.push("Tên miền cờ bạc / cá độ / spam độc hại không chính thống");
    }

    // 5. Brand Impersonation & Typosquatting Check
    const hostClean = host.replace(/[-_.]/g, "");
    for (const b of OFFICIAL_BRANDS) {
      if (b.domains.some((d) => hostMatches(host, d))) continue;
      // Direct keyword inside unofficial domain (e.g., vietcombank-verify.xyz, facebook-support.top)
      const hitKey = b.keys.find((k) => host.includes(k) || hostClean.includes(k));
      if (hitKey) {
        matchedBrand = b.brand;
        score += 75;
        reasons.push(`Giả mạo thương hiệu "${b.brand}" trên tên miền không chính thống (${host})`);
        break;
      }
      // Subdomain stuffing (e.g., vneid.gov.vn.evil.xyz)
      if (b.domains.some((d) => host.includes(d.replace(/\./g, "-")) || host.includes(d + "."))) {
        matchedBrand = b.brand;
        score += 80;
        reasons.push(`Nhồi tên miền "${b.brand}" vào subdomain giả mạo (${host})`);
        break;
      }
      // Typosquatting Levenshtein distance 1 on root label (length >= 6 to avoid false positives)
      for (const dom of b.domains) {
        const officialRoot = getRootLabel(dom);
        if (officialRoot.length >= 6 && rootLabel.length >= 6 && rootLabel !== officialRoot) {
          const dist = levenshtein(rootLabel, officialRoot);
          if (dist === 1) {
            matchedBrand = b.brand;
            score += 78;
            reasons.push(`Tên miền gần giống "${officialRoot}" (${b.brand}) — nghi ngờ giả mạo gõ nhầm (Typosquatting)`);
            break;
          }
        }
      }
      if (matchedBrand) break;
    }

    // 6. Risky TLD + Phishing/Scam Keywords
    const hasPhishKw = PHISHING_KEYWORDS_RE.test(fullLower);
    if (hasRiskyTld && hasPhishKw) {
      score += 55;
      reasons.push(`Đuôi tên miền rủi ro cao (.${tld}) kết hợp từ khóa nhạy cảm (xác minh / đăng nhập / nhận quà)`);
    } else if (hasRiskyTld && opts.fromSocial) {
      score += 35;
      reasons.push(`Liên kết từ mạng xã hội dẫn tới đuôi tên miền rủi ro cao (.${tld})`);
    }

    // 7. Malware executable / APK lure on unofficial sites (especially from Social Media)
    if (MALWARE_EXT_RE.test(u.pathname)) {
      const bonus = opts.fromSocial ? 65 : 40;
      score += bonus;
      reasons.push("Đường dẫn tải trực tiếp tệp thực thi/cài đặt (.apk / .exe / .msi) từ nguồn không chính thống");
    }

    // 8. Insecure HTTP on sensitive login/bank/OTP path
    if (u.protocol === "http:" && /(login|signin|bank|verify|otp|password|wallet|vneid|payment|checkout)/i.test(fullLower)) {
      score += 45;
      reasons.push("Trang yêu cầu thông tin nhạy cảm nhưng không có mã hóa HTTPS");
    }

    // 9. Excessive subdomain depth (>= 4 dots) with phishing terms
    if (parts.length >= 5 && hasPhishKw) {
      score += 35;
      reasons.push("Cấu trúc nhiều tên miền phụ bất thường kèm từ khóa xác minh");
    }

    score = Math.min(100, score);
    let level = "safe";
    if (score >= 65) level = "danger";
    else if (score >= 35) level = "warn";

    return {
      url: rawUrl,
      finalUrl: u.toString(),
      host,
      level,
      score,
      reasons,
      matchedBrand,
    };
  }

  globalThis.HyperSafeGuard = {
    inspectUrl,
    unwrapSocialRedirect,
    isOfficialDomain,
    OFFICIAL_BRANDS,
  };
})();
