// Manga symbols shared by the VRM and Live2D presenters: procedural canvas drawings (256x256),
// and which symbols each meme expression shows.

export const MEME_SYMBOLS = {
  smug: ["blush"], serious: [], shock: ["gloom"], dead_eye: ["sweat"], wink: ["blush", "sparkle"],
  cry: ["tears"], pout: ["anger"], sparkle: ["sparkle", "blush"], confused: ["question"],
};

function star(ctx, x, y, r) {
  ctx.beginPath();
  for (let i = 0; i < 8; i++) {
    const a = (i * Math.PI) / 4;
    const rr = i % 2 === 0 ? r : r * 0.28;
    ctx.lineTo(x + rr * Math.sin(a), y - rr * Math.cos(a));
  }
  ctx.closePath();
  ctx.fill();
}

export const DRAW = {
  sweat: (ctx) => {
    ctx.fillStyle = "#8fd3ff"; ctx.strokeStyle = "#2a6fa8"; ctx.lineWidth = 9;
    ctx.beginPath(); ctx.moveTo(128, 30);
    ctx.bezierCurveTo(175, 110, 200, 150, 200, 180); ctx.arc(128, 180, 72, 0, Math.PI);
    ctx.bezierCurveTo(56, 150, 81, 110, 128, 30); ctx.fill(); ctx.stroke();
    ctx.fillStyle = "#ffffff"; ctx.beginPath(); ctx.ellipse(100, 180, 12, 24, -0.3, 0, Math.PI * 2); ctx.fill();
  },
  anger: (ctx) => {
    ctx.strokeStyle = "#e0213a"; ctx.lineWidth = 22;
    for (let q = 0; q < 4; q++) {
      ctx.save(); ctx.translate(128, 128); ctx.rotate((q * Math.PI) / 2);
      ctx.beginPath(); ctx.arc(-62, -62, 46, 0.05 * Math.PI, 0.45 * Math.PI); ctx.stroke();
      ctx.restore();
    }
  },
  sparkle: (ctx) => {
    ctx.fillStyle = "#fff4a8"; star(ctx, 80, 90, 60); star(ctx, 190, 70, 34);
    ctx.fillStyle = "#ffffff"; star(ctx, 170, 185, 44); star(ctx, 80, 90, 24);
  },
  tears: (ctx) => {
    const grad = ctx.createLinearGradient(0, 0, 0, 256);
    grad.addColorStop(0, "rgba(120,200,255,0.95)"); grad.addColorStop(1, "rgba(120,200,255,0)");
    ctx.fillStyle = grad;
    for (const x of [62, 194]) { ctx.beginPath(); ctx.roundRect(x - 13, 40, 26, 210, 13); ctx.fill(); }
  },
  gloom: (ctx) => {
    for (let i = 0; i < 9; i++) {
      const grad = ctx.createLinearGradient(0, 0, 0, 170);
      grad.addColorStop(0, "rgba(70,60,140,0.85)"); grad.addColorStop(1, "rgba(70,60,140,0)");
      ctx.strokeStyle = grad; ctx.lineWidth = 7;
      ctx.beginPath(); ctx.moveTo(30 + i * 25, 0); ctx.lineTo(30 + i * 25, 120 + (i % 3) * 25); ctx.stroke();
    }
  },
  question: (ctx) => {
    ctx.font = "bold 210px sans-serif"; ctx.textAlign = "center"; ctx.textBaseline = "middle";
    ctx.lineWidth = 14; ctx.strokeStyle = "#ffffff"; ctx.strokeText("?", 128, 138);
    ctx.fillStyle = "#3a4cc0"; ctx.fillText("?", 128, 138);
  },
  blush: (ctx) => {
    for (const x of [58, 198]) {
      ctx.fillStyle = "rgba(255,110,150,0.45)";
      ctx.beginPath(); ctx.ellipse(x, 128, 50, 26, 0, 0, Math.PI * 2); ctx.fill();
      ctx.strokeStyle = "rgba(230,60,110,0.8)"; ctx.lineWidth = 6;
      for (const dx of [-22, 0, 22]) { ctx.beginPath(); ctx.moveTo(x + dx + 8, 112); ctx.lineTo(x + dx - 8, 144); ctx.stroke(); }
    }
  },
};
