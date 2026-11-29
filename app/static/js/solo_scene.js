(() => {
  const canvas = document.querySelector("[data-solo-art]");
  if (!canvas) return;
  const ctx = canvas.getContext("2d");
  if (!ctx) return;

  const W = 1200, H = 680;
  const { art, focus, light, depth, ambience, tint, accent } = canvas.dataset;
  const complete = canvas.dataset.soloSolved === "true";
  const active = complete ? "#7aeaca" : accent || "#58d6db";
  const glow = light === "warm" ? "#eeb074" : light === "signal" ? "#ea7864" : active;
  const base = tint || "#0d2433";
  let seed = 1;

  function random() {
    seed = (seed * 1664525 + 1013904223) >>> 0;
    return seed / 4294967296;
  }

  function tone(color, alpha) {
    return color + Math.round(alpha * 255).toString(16).padStart(2, "0");
  }

  function fillBox(x, y, width, height, color, radius = 0, edge = "") {
    ctx.beginPath();
    ctx.roundRect(x, y, width, height, radius);
    ctx.fillStyle = color;
    ctx.fill();
    if (edge) {
      ctx.lineWidth = 1.6;
      ctx.strokeStyle = edge;
      ctx.stroke();
    }
  }

  function polygon(points, fill, border = "", width = 1) {
    ctx.beginPath();
    points.forEach(([x, y], index) => index ? ctx.lineTo(x, y) : ctx.moveTo(x, y));
    ctx.closePath();
    ctx.fillStyle = fill;
    ctx.fill();
    if (border) {
      ctx.lineWidth = width;
      ctx.strokeStyle = border;
      ctx.stroke();
    }
  }

  function line(points, color, width = 1) {
    ctx.beginPath();
    points.forEach(([x, y], index) => index ? ctx.lineTo(x, y) : ctx.moveTo(x, y));
    ctx.lineWidth = width;
    ctx.strokeStyle = color;
    ctx.stroke();
  }

  function ellipse(x, y, rx, ry, fill, edge = "", width = 1) {
    ctx.beginPath();
    ctx.ellipse(x, y, rx, ry, 0, 0, Math.PI * 2);
    if (fill) {
      ctx.fillStyle = fill;
      ctx.fill();
    }
    if (edge) {
      ctx.lineWidth = width;
      ctx.strokeStyle = edge;
      ctx.stroke();
    }
  }

  function vertical(top, bottom, y0 = 0, y1 = H) {
    const gradient = ctx.createLinearGradient(0, y0, 0, y1);
    gradient.addColorStop(0, top);
    gradient.addColorStop(1, bottom);
    return gradient;
  }

  function bloom(x, y, radius, color, strength) {
    const gradient = ctx.createRadialGradient(x, y, 0, x, y, radius);
    gradient.addColorStop(0, tone(color, strength));
    gradient.addColorStop(1, tone(color, 0));
    ellipse(x, y, radius, radius, gradient);
  }

  function hull() {
    fillBox(0, 0, W, H, vertical("#061017", "#0a1920"));
    fillBox(0, 0, W, H, tone(base, 0.65));
    const upper = art === "engineering" ? 160 : 118;
    const lower = 480;
    polygon([[0, 0], [W, 0], [1034, upper], [166, upper]], vertical("#03080e", "#26333a"), "#3c4a50");
    polygon([[0, H], [W, H], [1034, lower], [166, lower]], vertical("#263c44", "#060e13", lower, H), "#324c54");
    polygon([[0, 0], [166, upper], [166, lower], [0, H]], vertical("#1c2d35", "#040a0d"), "#354c52");
    polygon([[W, 0], [1034, upper], [1034, lower], [W, H]], vertical("#17282c", "#050a10"), "#35454d");
    fillBox(167, upper, 865, lower - upper, vertical("#101f28", "#1a3035", upper, lower), 0, "#41545a");
    fillBox(167, upper, 865, lower - upper, tone(base, 0.34));
    for (const x of [0, 235, 445, 755, 965, W]) {
      line([[x, H], [600 + (x - 600) * 0.43, lower]], "#4c697764", 2);
    }
    for (const y of [490, 508, 532, 562, 604, 661]) line([[0, y], [W, y]], "#091318a6", 3);
    for (const x of [43, 156, 1024, 1144]) {
      polygon([[x, 20], [x + 22, 24], [x + 16, 640], [x - 7, 666]], vertical("#4a5d5f", "#16252b"), "#091319", 2);
      for (const y of [142, 229, 320, 444, 556, 609]) ellipse(x + 8, y, 3.7, 4, "#617777", "#182a30");
    }
    for (const x of [246, 790]) {
      fillBox(x - 5, 83, 180, 12, "#0a1217", 4, "#4b6064");
      fillBox(x, 86, 170, 4, glow, 2);
      bloom(x + 85, 100, 196, glow, 0.14);
    }
    for (const x of [186, 992]) {
      fillBox(x, 196, 24, 139, "#131d22", 3, "#45565c");
      for (let y = 207; y < 326; y += 9) line([[x + 4, y], [x + 20, y]], "#090e14", 3);
    }
  }

  function waterWindow(x, y, rx, ry) {
    ellipse(x, y, rx + 20, ry + 18, "#0b161e", "#667a7e", 7);
    ellipse(x, y, rx + 11, ry + 9, "#1d3941", "#071319", 3);
    ctx.save();
    ellipse(x, y, rx, ry, "#0c1720");
    ctx.clip();
    const dusk = depth === "abyss" ? "#071622" : depth === "shallow" ? "#216571" : "#133d51";
    fillBox(x - rx, y - ry, rx * 2, ry * 2, vertical(dusk, "#030810", y - ry, y + ry));
    bloom(x - rx * 0.25, y - ry, rx, active, depth === "abyss" ? 0.14 : 0.31);
    for (let n = 0; n < 8; n++) {
      const top = x - rx + random() * rx * 2;
      polygon([[top, y - ry], [top + 29, y - ry], [top - 55, y + ry], [top - 102, y + ry]], tone(active, 0.045));
    }
    const ground = [[x - rx, y + ry]];
    for (let dx = -rx; dx <= rx + 20; dx += 20) {
      ground.push([x + dx, y + ry * (0.57 + random() * 0.30)]);
    }
    ground.push([x + rx, y + ry]);
    polygon(ground, "#07121b");
    for (let n = 0; n < 105; n++) {
      const px = x + (random() - 0.5) * rx * 2;
      const py = y + (random() - 0.5) * ry * 2;
      ellipse(px, py, random() * 1.6 + 0.3, random() * 1.3 + 0.2, tone("#b5dce5", random() * 0.39));
    }
    if (depth !== "abyss") {
      for (let n = 0; n < 23; n++) {
        const px = x + (random() - 0.5) * rx * 0.8 + rx * 0.18;
        const py = y + (random() - 0.5) * ry * 0.60;
        const size = 3 + random() * 5;
        ellipse(px, py, size, size * 0.25, "#02090ed1");
        polygon([[px - size * 0.7, py], [px - size * 1.5, py - size * 0.6], [px - size * 1.5, py + size * 0.6]], "#03090f");
      }
    }
    ctx.restore();
    for (let n = 0; n < 16; n++) {
      const a = n / 16 * Math.PI * 2;
      ellipse(x + Math.cos(a) * (rx + 10), y + Math.sin(a) * (ry + 9), 3, 3, "#879a98", "#24373a");
    }
  }

  function consoleAt(x, y, style, mirror = false) {
    ctx.save();
    ctx.translate(x, y);
    if (mirror) ctx.scale(-1, 1);
    const color = style === "sample" ? "#52777c" : "#476067";
    polygon([[-94, -63], [52, -80], [91, -48], [-74, -28]], "#45666c", "#7d9294", 2);
    polygon([[-94, -63], [-74, -28], [-74, 70], [-96, 42]], "#14252d", "#4b5b62", 2);
    polygon([[-74, -28], [91, -48], [89, 54], [-74, 70]], vertical("#263e46", "#12232b", -48, 70), "#5c7377", 2);
    fillBox(-59, -18, 125, 53, "#071822", 6, color);
    if (style === "sample") {
      for (let n = 0; n < 5; n++) {
        const dx = -47 + n * 24;
        fillBox(dx, -15, 12, 39, "#173e4c", 5, "#79b4b4");
        fillBox(dx + 1, n % 2 ? 1 : 8, 10, n % 2 ? 22 : 15, tone(active, 0.56), 3);
        fillBox(dx, -15, 12, 5, "#acc4b6", 1);
      }
    } else if (style === "recorder") {
      fillBox(-46, -15, 95, 41, "#b2b1a0", 0, "#e8ccaa");
      for (let n = 0; n < 6; n++) line([[-45, -7 + n * 6], [47, -7 + n * 6]], "#7c806477");
      line([[-43, 17], [-29, 12], [-19, 14], [-7, -4], [7, 9], [21, 5], [37, -6], [46, -4]], "#485c58", 2);
      ellipse(-48, 4, 10, 23, "#84968d", "#364b51", 3);
    } else if (style === "valves") {
      for (const dx of [-37, 4, 45]) {
        ellipse(dx, 7, 14, 14, "#14262e", "#ad8763", 3);
        line([[dx - 9, 7], [dx + 9, 7]], "#b48a64", 2.5);
        line([[dx, -2], [dx, 16]], "#b48a64", 2.5);
        ellipse(dx, 7, 3, 3, active);
      }
    } else {
      for (let n = 0; n < 7; n++) line([[-53, -11 + n * 7], [59, -11 + n * 7]], tone(active, 0.09));
      const waveform = [];
      for (let tick = 0; tick < 22; tick++) {
        waveform.push([-51 + tick * 5, 10 - Math.sin(tick * 1.8) * (3 + random() * 10)]);
      }
      line(waveform, tone(active, .84), 1.7);
    }
    for (const dx of [-51, -33, -15, 4, 23, 42, 61]) ellipse(dx, 49, 3.7, 3.7, dx < 4 ? active : "#455a5c");
    bloom(5, 9, 125, active, 0.16);
    ctx.restore();
  }

  function pipes() {
    for (let n = 0; n < 5; n++) {
      const x = 260 + n * 166;
      const pipe = [[x - 50, 118], [x + 38, 161], [x + 38, 374], [x - 33, 468]];
      line(pipe, "#071017", 29);
      line(pipe, n % 2 ? "#566b70" : "#765549", 21);
      line(pipe.map(([px, py]) => [px - 4, py - 2]), "#9d82745a", 4);
      for (const y of [199, 303, 354]) {
        fillBox(x + 22, y, 33, 11, "#2a4044", 3, "#687879");
        ellipse(x + 38, y + 24, 18, 18, "#12232d", "#9a7969", 4);
        line([[x + 28, y + 17], [x + 48, y + 32]], "#b09173", 4);
      }
    }
    fillBox(481, 168, 240, 260, "#11252e", 44, "#627674");
    ellipse(601, 270, 66, 85, "#0a2229", "#536a6d", 9);
    ellipse(601, 270, 46, 57, tone(active, 0.33), active, 2);
    bloom(601, 269, 210, active, 0.30);
    line([[533, 423], [508, 476], [451, 512]], "#63868b", 8);
    line([[669, 423], [701, 476], [755, 512]], "#63868b", 8);
  }

  function submarine() {
    polygon([[260, 623], [513, 498], [712, 498], [975, 623]], vertical("#183541", "#0c1720", 495, 623), "#749092", 3);
    line([[466, 559], [700, 559]], active, 3);
    const shell = vertical("#b28a59", "#443c36", 299, 466);
    ellipse(598, 391, 163, 81, shell, "#a88e70", 4);
    ellipse(634, 377, 82, 65, "#162834", "#837c67", 9);
    ellipse(634, 377, 63, 50, vertical("#36677a", "#081b25", 331, 424), "#af987c", 4);
    ellipse(618, 363, 32, 17, "#5eb8c746");
    line([[441, 403], [422, 421], [420, 452], [499, 459]], "#aa8359", 12);
    fillBox(472, 422, 91, 16, "#1c2c31", 3, "#8e7f60");
    for (const x of [528, 711]) {
      fillBox(x - 16, 454, 34, 19, "#232d31", 4, "#856a50");
      ellipse(x, 449, 14, 7, active);
      bloom(x, 449, 109, active, 0.30);
    }
  }

  function film() {
    ctx.globalCompositeOperation = "screen";
    bloom(320, 156, 330, glow, ambience === "fault" && !complete ? 0.09 : 0.16);
    bloom(913, 380, 310, active, complete ? 0.25 : 0.10);
    ctx.globalCompositeOperation = "source-over";
    for (let i = 0; i < 2600; i++) {
      ctx.fillStyle = random() > 0.5 ? "#c5d4ca11" : "#01070d20";
      ctx.fillRect(random() * W, random() * H, 1.6, 1.6);
    }
    const shade = ctx.createRadialGradient(602, 337, 180, 602, 337, 782);
    shade.addColorStop(0, "#050b1200");
    shade.addColorStop(1, "#02070ccc");
    fillBox(0, 0, W, H, shade);
  }

  function draw() {
    const width = canvas.clientWidth;
    const height = canvas.clientHeight;
    if (!width || !height) return;
    const ratio = Math.min(window.devicePixelRatio || 1, 2);
    canvas.width = Math.round(width * ratio);
    canvas.height = Math.round(height * ratio);
    ctx.setTransform(canvas.width / W, 0, 0, canvas.height / H, 0, 0);
    seed = [...art, ...focus, ...depth].reduce((value, char) => value * 31 + char.charCodeAt(0) >>> 0, 19);
    hull();
    if (art === "observatory") {
      waterWindow(600, 283, focus === "porthole" ? 361 : 328, 151);
    } else if (art === "engineering") {
      if (focus === "porthole") waterWindow(854, 232, 101, 70);
      pipes();
    } else if (art === "dock") {
      waterWindow(597, 301, focus === "submersible" ? 240 : 211, 194);
      submarine();
    } else {
      waterWindow(541, 260, focus === "porthole" ? 163 : 127, 122);
      fillBox(743, 178, 184, 302, "#14262d", 21, "#768780");
      fillBox(760, 196, 150, 268, "#253e43", 17, "#0b171b");
      line([[835, 196], [835, 464]], "#08141a", 4);
      fillBox(797, 207, 70, 5, ambience === "fault" && !complete ? "#344d54" : active, 2);
      if (complete) bloom(835, 208, 92, active, 0.40);
    }
    if (art !== "dock") {
      const styles = {
        arrival: ["instrument", "recorder"],
        observatory: ["sample", "instrument"],
        engineering: ["recorder", "valves"],
      }[art];
      const stage = canvas.closest("[data-solo-campaign]");
      const pins = stage ? stage.querySelectorAll("[data-solo-hotspot]") : [];
      if (pins.length === 2) {
        pins.forEach((pin, index) => {
          const x = Number.parseFloat(pin.style.getPropertyValue("--spot-x"));
          const y = Number.parseFloat(pin.style.getPropertyValue("--spot-y"));
          if (Number.isFinite(x) && Number.isFinite(y)) {
            consoleAt(x * W / 100, Math.min(570, y * H / 100 + 61), styles[index], Boolean(index));
          }
        });
      } else {
        consoleAt(285, 413, styles[0]);
        consoleAt(921, 406, styles[1], true);
      }
    }
    film();
  }

  if (typeof ResizeObserver === "function") new ResizeObserver(draw).observe(canvas);
  draw();
})();
