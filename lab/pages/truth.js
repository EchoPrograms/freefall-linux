// Posts where the data-k elements really are on the screen, one rectangle per line of text.
(() => {
  let last;
  const post = () => {
    const rects = {};
    for (const e of document.querySelectorAll('[data-k]'))
      for (const r of e.getClientRects())
        if (r.left >= 0 && r.top >= 0 && r.right <= innerWidth && r.bottom <= innerHeight)
          (rects[e.dataset.k] ||= []).push([r.x + mozInnerScreenX, r.y + mozInnerScreenY, r.width, r.height].map(Math.round).concat(e.textContent.trim()));
    const now = JSON.stringify(rects);
    if (now !== last) { last = now; save({rects}); }
  };
  addEventListener('load', post);
  addEventListener('resize', post);
  addEventListener('scroll', post, true);
  document.fonts.ready.then(post);
})();
