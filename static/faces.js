(() => {
  'use strict';
  // Same resting geometry as expressions.POSES. No session or device data.
  const poses = {
    neutral:   [9, .19, 0, 9, 0, 0, 0],
    warm:      [7, .10, 4, 15, 0, 0, 1],
    curious:   [12, .08, 0, 6, .105, 4, 4],
    delighted: [4, 0, 15, 23, 0, 0, 5],
    unsure:    [8, -.20, 0, -3, -.08, 3, 0],
    surprised: [19, 0, 0, 0, 0, 0, 7],
    calm:      [4, .05, -5, 8, 0, 0, -3],
    listening: [15, .03, 2, 3, -.14, -2, 2],
    thinking:  [6, -.05, 0, 0, .08, 3, 0],
    speaking:  [10, .14, 3, 12, 0, 0, 2],
    reading:   [5, .02, -3, 2, 0, 0, -8],
    done:      [8, .05, 7, 18, .05, -3, 3],
    error:     [4, .34, -4, -14, 0, 0, 0]
  };
  const {abs, max, min, sin, sqrt, PI} = Math;
  const ease = value => {
    const u = min(1, max(0, value));
    return u * u * (3 - 2 * u);
  };
  // Python round() resolves half pixels in favor of the even neighbor.
  const round = v => abs(v % 1) === .5 ? Math.round(v / 2) * 2 : Math.round(v);

  function frame(name, t) {
    if (name === 'doze') {
      const shut = ease(t / 1.25);
      const yawn = ease((t - .45) / 1.3) * (1 - ease((t - 2.2) / 1.05));
      const groan = ease((t - 2.65) / .55) * (1 - ease((t - 3.35) / .85));
      const rest = ease((t - 3.3) / 1.45);
      const breath = sin((t - 4.75) * PI / 2.5) * rest;
      return [200 + round(groan * 3 * sin(t * 17)), 104 + round(11 * rest - 7 * yawn + 2 * breath),
        Number((-.055 * yawn + .075 * rest).toFixed(2)), 10 - round(8 * shut), round(9 - 9 * yawn - 16 * groan - 4 * rest),
        [], round(22 * yawn + 3 * groan), Number((.19 * (1 - shut)).toFixed(2)),
        round(-10 * shut + 15 * groan), 0, round(45 - 24 * yawn - 10 * rest)];
    }
    let [h, slope, arch, smile, tilt, asym, lift] = poses[name];
    let x = 0, y = 2 * sin(1.7 * t) - lift, dots = [], mouth = name === 'surprised' ? 9 : 0;
    if (name === 'listening' && t < .52) y += 9 * sin(PI * t / .52) ** 2;
    if (name === 'thinking') {
      x = 13 * sin(2.3 * t);
      y -= 10;
      dots = [0, 1, 2].map(i => round(3.5 + 1.6 * sin(t * 7 - i * 1.4)));
    }
    if (name === 'speaking') {
      mouth = round(4 + 13 * sin(8 * t) ** 2);
      y -= mouth * .14;
    }
    if (name === 'reading') {
      const line = t % 1.65;
      x = 32 * (ease(line / 1.3) - ease((line - 1.3) / .35)) - 16;
      if (line > 1.3) y += 4 * sin(PI * (line - 1.3) / .35) ** 2;
    }
    if (name === 'done' && t % 2.2 < .66) {
      const wink = sin(PI * (t % 2.2) / .66) ** 2;
      y += 12 * wink;
      asym -= 5 * wink;
    }
    if (name === 'error' && t % 2 < .85) {
      const beat = PI * (t % 2) / .85;
      x += 10 * sin(4 * beat) * sin(beat);
    }
    const blink = min(1, abs(t % 5.3 - 2.5) * 9);
    return [200 + round(x), 104 + round(y), Number(tilt.toFixed(2)), 1 + round(h * blink),
      smile, dots, mouth, slope, arch, round(asym * blink), 45];
  }

  // Replicate lapis_face.draw's 400 × 240 monochrome columns, not a font or emoji.
  function draw(ctx, [x, y, roll, h, smile, dots, opening, slope, arch, asym, width]) {
    ctx.fillStyle = '#000';
    ctx.fillRect(0, 0, 400, 240);
    ctx.fillStyle = '#fff';
    function bar(px, py, r) {
      const top = round(py - r);
      ctx.fillRect(px, top, 1, round(py + r) - top + 1);
    }
    for (const side of [-1, 1]) {
      const height = max(1, h + side * asym), edge = min(height, 3);
      for (let i = -29; i <= 29; i++) {
        const dx = side * 66 + i;
        const r = edge * sqrt(1 - (max(0, abs(i) - 26) / 3) ** 2);
        bar(x + dx, y - 31 + dx * roll - side * i * slope + arch * ((i / 29) ** 2 - .5), height - edge + r);
      }
    }
    for (let i = -width; i <= width; i++) {
      bar(x + i - round(roll * 51), y + 51 + i * roll - smile * (i / (width - 3)) ** 2,
        sqrt(12.25 - max(0, abs(i) - width + 3) ** 2) + opening * sqrt(1 - (i / width) ** 2));
    }
    dots.forEach((r, n) => {
      for (let i = -r; i <= r; i++) bar(182 + 18 * n + i, 196, sqrt(r * r - i * i));
    });
  }

  function mount(container, onPick) {
    const picker = typeof onPick === 'function';
    container.classList.add('voice-faces');
    container.replaceChildren();
    for (const name of [...Object.keys(poses), 'doze']) {
      const item = document.createElement(picker ? 'button' : 'div');
      const canvas = document.createElement('canvas');
      canvas.width = 400;
      canvas.height = 240;
      canvas.setAttribute('aria-hidden', 'true');
      const label = name === 'doze' ? 'Sleep' : name[0].toUpperCase() + name.slice(1);
      item.className = 'voice-face';
      item.dataset.look = name;
      item.append(canvas, label);
      container.append(item);
      const ctx = canvas.getContext('2d');
      const still = frame(name, name === 'doze' ? 4.75 : name === 'done' ? .33 : .2);
      if (ctx) draw(ctx, still);
      if (!picker) continue;
      item.type = 'button';
      item.addEventListener('click', () => onPick(name, item));
      if (!ctx) continue;
      // Short local demos only on deliberate focus or hover. No gallery-wide loop.
      let animation = 0;
      function play() {
        const reduced = window.matchMedia('(prefers-reduced-motion: reduce)');
        if (animation || reduced.matches || item.disabled) return;
        const start = performance.now();
        let last = -1;
        function tick(now) {
          const t = max(0, now - start) / 1000;
          if (t >= (name === 'doze' ? 5 : 4) || reduced.matches || !item.isConnected || document.hidden ||
              !item.matches(':hover, :focus-visible')) {
            draw(ctx, still);
            animation = 0;
            return;
          }
          if (t - last >= .05) {
            draw(ctx, frame(name, t));
            last = t;
          }
          animation = requestAnimationFrame(tick);
        }
        animation = requestAnimationFrame(tick);
      }
      item.addEventListener('focus', play);
      item.addEventListener('pointerenter', play);
    }
  }
  window.VoiceFaces = {mount};
})();
