(() => {
  const page = document.querySelector(".detail-page");
  const checkout = page?.querySelector(".product-detail .checkout");
  const price = document.querySelector(".product-detail .sale-price strong");
  if (!checkout || !price) return;

  const bar = document.createElement("div");
  bar.className = "checkout-bar";
  bar.inert = true;
  const link = checkout.cloneNode(true);
  link.removeAttribute("data-bar-label");
  const label = checkout.dataset.barLabel;
  if (label) {
    // Label kecil di atas harga, biar jelas yang dibeli itu apa.
    const info = document.createElement("span");
    info.className = "checkout-bar-info";
    const small = document.createElement("small");
    small.textContent = label;
    info.append(small, price.cloneNode(true));
    bar.append(info, link);
  } else {
    bar.append(price.cloneNode(true), link);
  }
  page.append(bar);

  let pending = false;
  let lastTurn = Math.max(0, window.scrollY);
  const scrollThreshold = 12;
  function update() {
    pending = false;
    // Clamp elastic overscroll so releasing at the footer doesn't count as scrolling up.
    const y = Math.max(0, Math.min(window.scrollY, document.documentElement.scrollHeight - window.innerHeight));
    const pastCheckout = checkout.getBoundingClientRect().bottom <= 0;
    const wasVisible = !bar.inert;
    let show = wasVisible;
    if (!pastCheckout) {
      show = false;
      lastTurn = y;
    } else if (show) {
      lastTurn = Math.max(lastTurn, y);
      show = y > lastTurn - scrollThreshold || document.activeElement === link;
    } else {
      lastTurn = Math.min(lastTurn, y);
      show = y >= lastTurn + scrollThreshold;
    }
    if (show !== wasVisible) {
      lastTurn = y;
      if (!show && document.activeElement === link) checkout.focus({ preventScroll: true });
      bar.inert = !show;
    }
  }
  function scheduleUpdate() {
    if (pending) return;
    pending = true;
    requestAnimationFrame(update);
  }
  window.addEventListener("scroll", scheduleUpdate, { passive: true });
  window.addEventListener("resize", scheduleUpdate);
  window.addEventListener("pageshow", scheduleUpdate);
  new ResizeObserver(scheduleUpdate).observe(document.querySelector(".product-detail"));
  // A fragment link or history restore may open the page below the original button.
  bar.inert = checkout.getBoundingClientRect().bottom > 0;
  update();
})();
