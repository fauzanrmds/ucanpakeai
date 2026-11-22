const rail = document.querySelector("#shorts");
const previous = document.querySelector("#previous");
const next = document.querySelector("#next");

function updateButtons() {
  previous.disabled = rail.scrollLeft <= 2;
  next.disabled = rail.scrollLeft >= rail.scrollWidth - rail.clientWidth - 2;
}

function slide(direction) {
  const [first, second] = rail.children;
  const distance = second.offsetLeft - first.offsetLeft;
  rail.scrollBy({
    left: direction * distance,
    behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "instant" : "smooth"
  });
}

previous.addEventListener("click", () => slide(-1));
next.addEventListener("click", () => slide(1));
rail.addEventListener("scroll", updateButtons, { passive: true });
new ResizeObserver(updateButtons).observe(rail);
updateButtons();
