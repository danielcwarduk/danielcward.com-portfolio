const gallery = document.querySelector<HTMLElement>('.gallery')!;
const columns = [...gallery.querySelectorAll<HTMLElement>('.column')];
const photos = [...gallery.querySelectorAll<HTMLAnchorElement>('.photo')].sort((a,b) => Number(a.dataset.order) - Number(b.dataset.order));
const groups = document.querySelector<HTMLElement>('.filter-groups')!;
const categories = JSON.parse(groups.dataset.categoryGroups!);
const mainFilters = groups.querySelector<HTMLElement>('.main-filters')!;
const subjectFilters = groups.querySelector<HTMLElement>('.subject-filters')!;
const search = document.querySelector<HTMLInputElement>('#gallery-search')!;
const accessibilityMenu = document.querySelector<HTMLDetailsElement>('.accessibility-menu')!;
const settingButtons = [...accessibilityMenu.querySelectorAll<HTMLButtonElement>('[data-setting]')];
const resetAccessibility = accessibilityMenu.querySelector<HTMLButtonElement>('.reset-accessibility')!;
const accessibilitySummary = accessibilityMenu.querySelector<HTMLElement>('summary')!;
const empty = document.querySelector<HTMLElement>('#empty')!;
let mainCategory = 'All';
let subjectCategory = 'All';
const imageUpgradeQueue: HTMLAnchorElement[] = [];
const upgradedImages = new Map<HTMLAnchorElement, HTMLImageElement>();
const imageUpgradeLimit = 2;
let activeImageUpgrades = 0;
let photoObserver: IntersectionObserver | undefined;
const motionQuery = matchMedia('(prefers-reduced-motion: reduce)');
function readPreference(key: string) {
  try { return localStorage.getItem(key); } catch { return null; }
}
let savedMotionPreference = readPreference('gallery-motion-preference');
let savedContrastPreference = readPreference('gallery-contrast-preference');
let savedTextPreference = readPreference('gallery-text-preference');
let reduceMotion = savedMotionPreference === null ? motionQuery.matches : savedMotionPreference === 'reduce';
let highContrast = savedContrastPreference === 'on';
let largerText = savedTextPreference === 'on';

function applyAccessibilityPreferences() {
  const root = document.documentElement;
  root.dataset.reduceMotion = String(reduceMotion);
  root.dataset.highContrast = String(highContrast);
  root.dataset.largeText = String(largerText);
  for (const button of settingButtons) {
    const enabled = button.dataset.setting === 'motion' ? reduceMotion
      : button.dataset.setting === 'contrast' ? highContrast : largerText;
    button.setAttribute('aria-pressed', String(enabled));
    button.querySelector<HTMLElement>('.setting-state')!.textContent = enabled ? 'On' : 'Off';
  }
}

function setPreference(setting: string, enabled: boolean) {
  const value = enabled ? 'on' : 'off';
  try {
    if (setting === 'motion') {
      savedMotionPreference = enabled ? 'reduce' : 'full';
      localStorage.setItem('gallery-motion-preference', savedMotionPreference);
      reduceMotion = enabled;
    } else if (setting === 'contrast') {
      savedContrastPreference = value;
      localStorage.setItem('gallery-contrast-preference', value);
      highContrast = enabled;
    } else {
      savedTextPreference = value;
      localStorage.setItem('gallery-text-preference', value);
      largerText = enabled;
    }
  } catch {
    if (setting === 'motion') { savedMotionPreference = enabled ? 'reduce' : 'full'; reduceMotion = enabled; }
    else if (setting === 'contrast') { savedContrastPreference = value; highContrast = enabled; }
    else { savedTextPreference = value; largerText = enabled; }
  }
  applyAccessibilityPreferences();
  if (setting === 'motion') arrange();
}

function makeButton(label: string, attribute: string, pressed = false) {
  const button = document.createElement('button');
  button.type = 'button';
  button.textContent = label;
  button.dataset[attribute] = label;
  button.setAttribute('aria-pressed', String(pressed));
  return button;
}

function photoTags(photo: HTMLAnchorElement, field: 'category1' | 'category2') {
  const raw = photo.dataset[field];
  if (!raw) return [];
  try {
    const parsed: unknown = JSON.parse(raw);
    if (Array.isArray(parsed)) return parsed.filter((tag): tag is string => typeof tag === 'string');
  } catch {
    // Read older single-tag entries while the editor migrates them to arrays.
  }
  return [raw];
}

function setPressed(container: HTMLElement, current: string, key: string) {
  for (const button of container.querySelectorAll('button')) {
    button.setAttribute('aria-pressed', String(button.dataset[key] === current));
  }
}

function showSubjectFilters() {
  subjectFilters.replaceChildren();
  if (mainCategory === 'All') {
    subjectCategory = 'All';
    subjectFilters.hidden = true;
    return;
  }
  const approved: string[] = categories.subject[mainCategory] ?? [];
  const available = approved.filter((tag: string) => photos.some(photo =>
    photoTags(photo, 'category1').includes(mainCategory) && photoTags(photo, 'category2').includes(tag)));
  if (!available.includes(subjectCategory)) subjectCategory = 'All';
  subjectFilters.setAttribute('aria-label', `Tags for ${mainCategory}`);
  subjectFilters.append(makeButton('All', 'subjectCategory', subjectCategory === 'All'));
  for (const label of available) subjectFilters.append(makeButton(label, 'subjectCategory', subjectCategory === label));
  subjectFilters.hidden = false;
}

function matches(photo: HTMLAnchorElement) {
  const query = search.value.trim().toLocaleLowerCase();
  const matchesMain = mainCategory === 'All' || photoTags(photo, 'category1').includes(mainCategory);
  const matchesSubject = subjectCategory === 'All' || photoTags(photo, 'category2').includes(subjectCategory);
  const matchesSearch = !query || [photo.dataset.title, photo.dataset.description]
    .some(value => value?.toLocaleLowerCase().includes(query));
  return matchesMain && matchesSubject && matchesSearch;
}

function queueImageUpgrade(photo: HTMLAnchorElement) {
  const thumbnail = photo.querySelector<HTMLImageElement>('img')!;
  if (photo.hidden || !matches(photo) || thumbnail.dataset.upgradeState || !thumbnail.dataset.fullSrc) return;
  thumbnail.dataset.upgradeState = 'queued';
  imageUpgradeQueue.push(photo);
  runImageUpgradeQueue();
}

function runImageUpgradeQueue() {
  while (activeImageUpgrades < imageUpgradeLimit && imageUpgradeQueue.length) {
    const photo = imageUpgradeQueue.shift()!;
    const thumbnail = photo.querySelector<HTMLImageElement>('img')!;
    if (photo.hidden || !matches(photo) || !photo.dataset.nearViewport) {
      delete thumbnail.dataset.upgradeState;
      continue;
    }
    activeImageUpgrades++;
    thumbnail.dataset.upgradeState = 'loading';
    void (async () => {
      const large = new Image();
      large.className = 'photo-upgrade';
      large.alt = '';
      large.setAttribute('aria-hidden', 'true');
      large.width = Number(thumbnail.getAttribute('width'));
      large.height = Number(thumbnail.getAttribute('height'));
      large.decoding = 'async';
      large.fetchPriority = 'low';
      large.loading = 'eager';
      try {
        await thumbnail.decode();
        if (photo.hidden || !matches(photo) || !photo.dataset.nearViewport) {
          delete thumbnail.dataset.upgradeState;
          return;
        }
        large.src = thumbnail.dataset.fullSrc!;
        await large.decode();
        if (photo.hidden || !matches(photo) || !photo.dataset.nearViewport) {
          delete thumbnail.dataset.upgradeState;
          return;
        }
        photo.append(large);
        requestAnimationFrame(() => photo.classList.add('is-upgraded'));
        thumbnail.dataset.upgradeState = 'ready';
        upgradedImages.set(photo, large);
      } catch {
        if (!photo.hidden && photo.dataset.nearViewport && matches(photo)) thumbnail.dataset.upgradeState = 'failed';
        else delete thumbnail.dataset.upgradeState;
      } finally {
        activeImageUpgrades--;
        runImageUpgradeQueue();
      }
    })();
  }
}

function updatePhotoObservation() {
  if (!photoObserver) {
    for (const photo of photos.filter(photo => !photo.hidden && matches(photo)).slice(0, 3)) {
      photo.dataset.nearViewport = 'true';
      queueImageUpgrade(photo);
    }
    return;
  }
  for (const photo of photos) {
    photoObserver.unobserve(photo);
    photoObserver.observe(photo);
  }
}

function observePhotoImages() {
  if (!('IntersectionObserver' in window)) {
    for (const photo of photos.slice(0, 3)) {
      photo.dataset.nearViewport = 'true';
      queueImageUpgrade(photo);
    }
    return;
  }
  photoObserver = new IntersectionObserver(entries => {
    for (const entry of entries) {
      const photo = entry.target as HTMLAnchorElement;
      const thumbnail = photo.querySelector<HTMLImageElement>('img')!;
      if (entry.isIntersecting && !photo.hidden && matches(photo)) {
        photo.dataset.nearViewport = 'true';
        if (!upgradedImages.has(photo)) queueImageUpgrade(photo);
        continue;
      }
      delete photo.dataset.nearViewport;
      const queued = imageUpgradeQueue.indexOf(photo);
      if (queued !== -1) {
        imageUpgradeQueue.splice(queued, 1);
        delete thumbnail.dataset.upgradeState;
      }
      const large = upgradedImages.get(photo);
      if (large) {
        photo.classList.remove('is-upgraded');
        large.remove();
        upgradedImages.delete(photo);
        delete thumbnail.dataset.upgradeState;
      } else if (thumbnail.dataset.upgradeState === 'failed') {
        delete thumbnail.dataset.upgradeState;
      }
    }
  }, { rootMargin: '450px 0px', threshold: 0.01 });
  for (const photo of photos) photoObserver.observe(photo);
}

function packVisiblePhotos(visiblePhotos: HTMLAnchorElement[]) {
  const count = getComputedStyle(gallery).gridTemplateColumns.split(' ').length;
  const heights = Array<number>(count).fill(0);
  const gap = parseFloat(getComputedStyle(gallery).gap);
  const columnWidth = (gallery.clientWidth - gap * (count - 1)) / count;
  for (const photo of visiblePhotos) {
    if (photo.hidden) continue;
    const image = photo.querySelector('img')!;
    const column = heights.indexOf(Math.min(...heights));
    columns[column].append(photo);
    const cardHeight = columnWidth * Number(image.getAttribute('height')) / Number(image.getAttribute('width'));
    heights[column] += cardHeight + gap;
  }
}

function arrange() {
  const matching: HTMLAnchorElement[] = [];
  for (const photo of photos) {
    if (!matches(photo)) {
      photo.hidden = true;
      continue;
    }
    photo.hidden = false;
    matching.push(photo);
  }
  packVisiblePhotos(matching);
  empty.hidden = matching.length > 0;
  updatePhotoObservation();
}

applyAccessibilityPreferences();
accessibilityMenu.addEventListener('keydown', event => {
  if (event.key === 'Escape' && accessibilityMenu.open) {
    accessibilityMenu.open = false;
    accessibilitySummary.focus();
  }
});
document.addEventListener('pointerdown', event => {
  if (!accessibilityMenu.contains(event.target as Node)) accessibilityMenu.open = false;
});
for (const label of ['All', ...categories.main]) {
  const button = makeButton(label, 'mainCategory', label === 'All');
  if (label !== 'All' && !photos.some(photo => photoTags(photo, 'category1').includes(label))) {
    button.disabled = true;
    button.title = 'No photographs yet';
    button.setAttribute('aria-label', `${label}, no photographs yet`);
  }
  mainFilters.append(button);
}
mainFilters.hidden = false;
showSubjectFilters();
mainFilters.addEventListener('click', event => {
  const button = (event.target as HTMLElement).closest<HTMLButtonElement>('button[data-main-category]');
  if (!button) return;
  mainCategory = button.dataset.mainCategory!;
  subjectCategory = 'All';
  setPressed(mainFilters, mainCategory, 'mainCategory');
  showSubjectFilters();
  arrange();
  updatePhotoObservation();
});
subjectFilters.addEventListener('click', event => {
  const button = (event.target as HTMLElement).closest<HTMLButtonElement>('button[data-subject-category]');
  if (!button) return;
  subjectCategory = button.dataset.subjectCategory!;
  setPressed(subjectFilters, subjectCategory, 'subjectCategory');
  arrange();
  updatePhotoObservation();
});
search.addEventListener('input', () => { arrange(); updatePhotoObservation(); });
for (const button of settingButtons) button.addEventListener('click', () => {
  const setting = button.dataset.setting!;
  const current = setting === 'motion' ? reduceMotion : setting === 'contrast' ? highContrast : largerText;
  setPreference(setting, !current);
});
resetAccessibility.addEventListener('click', () => {
  savedMotionPreference = null;
  savedContrastPreference = null;
  savedTextPreference = null;
  reduceMotion = motionQuery.matches;
  highContrast = false;
  largerText = false;
  try {
    localStorage.removeItem('gallery-motion-preference');
    localStorage.removeItem('gallery-contrast-preference');
    localStorage.removeItem('gallery-text-preference');
  } catch {}
  applyAccessibilityPreferences();
  arrange();
});
motionQuery.addEventListener('change', event => {
  if (savedMotionPreference === null) {
    reduceMotion = event.matches;
    applyAccessibilityPreferences();
    arrange();
  }
});
for (const query of ['(width < 900px)', '(width < 560px)']) matchMedia(query).addEventListener('change', () => {
  arrange();
  updatePhotoObservation();
});
observePhotoImages();
arrange();

const dialog = document.querySelector('dialog')!;
const closeButton = dialog.querySelector<HTMLButtonElement>('.close')!;
const card = dialog.querySelector<HTMLButtonElement>('.card')!;
const front = dialog.querySelector<HTMLElement>('.front')!;
const back = dialog.querySelector<HTMLElement>('.back')!;
const description = back.querySelector<HTMLElement>('.note')!;
const print = dialog.querySelector<HTMLImageElement>('#print')!;
let opener: HTMLAnchorElement;
let flight: Animation | undefined;
let closing = false;

function flip(reverse: boolean) {
  card.setAttribute('aria-pressed', String(reverse));
  card.setAttribute('aria-label', reverse ? back.textContent + '. Show photograph' : opener.dataset.title + '. Show description');
  front.setAttribute('aria-hidden', String(reverse));
  back.setAttribute('aria-hidden', String(!reverse));
}
function animateThumbnail(closing: boolean, duration = 260) {
  flight?.cancel();
  if (reduceMotion) return;
  const thumb = opener.getBoundingClientRect();
  const frame = card.getBoundingClientRect();
  const inset = getComputedStyle(front);
  const image = new DOMRect(frame.x + parseFloat(inset.paddingLeft),
    frame.y + parseFloat(inset.paddingTop), print.offsetWidth, print.offsetHeight);
  const dx = thumb.x + thumb.width / 2 - image.x - image.width / 2;
  const dy = thumb.y + thumb.height / 2 - image.y - image.height / 2;
  const scale = thumb.width / image.width;
  const viewer = dialog.querySelector<HTMLElement>('.viewer')!;
  const bounds = viewer.getBoundingClientRect();
  viewer.style.transformOrigin = (image.x + image.width/2 - bounds.x)+'px '+(image.y + image.height/2 - bounds.y)+'px';
  flight = viewer.animate([{transform:'translate('+dx+'px,'+dy+'px) scale('+scale+')'}, { transform:'none' }], {
    duration, easing:'ease-in-out', direction:closing?'reverse':'normal', fill:'both'
  });
  return flight.finished.catch(() => {});
}
for (const photo of photos) photo.addEventListener('click', async event => {
  if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
  event.preventDefault();
  opener = photo;
  const img = photo.querySelector('img')!;
  print.width = Number(img.getAttribute('width'));
  print.height = Number(img.getAttribute('height'));
  print.fetchPriority = 'high';
  print.src = img.dataset.fullSrc || img.src;
  print.alt = img.alt;
  dialog.querySelector('#title')!.textContent = photo.dataset.title!;
  description.textContent = photo.dataset.description!;
  try {
    await print.decode();
  } catch {
    if (opener === photo && !dialog.open) window.location.assign(photo.href);
    return;
  }
  if (opener !== photo || dialog.open) return;
  flip(false);
  dialog.showModal();
  await animateThumbnail(false);
  if (dialog.open && !closing) closeButton.hidden = false;
});
async function closeViewer() {
  if (closing) return;
  closing = true;
  closeButton.hidden = true;
  flip(false);
  const faces = card.querySelector<HTMLElement>('.faces')!;
  const turn = faces.getAnimations().find(animation => animation instanceof CSSTransition && animation.transitionProperty === 'transform');
  const duration = Number(turn?.effect?.getComputedTiming().endTime) || 260;
  await animateThumbnail(true, duration);
  dialog.close();
  flight?.cancel();
  opener.focus({preventScroll:true});
  closing = false;
}
card.addEventListener('click', () => { if (!closing) flip(card.getAttribute('aria-pressed') !== 'true'); });
closeButton.addEventListener('click', closeViewer);
dialog.addEventListener('cancel', event => { event.preventDefault(); closeViewer(); });
dialog.addEventListener('click', event => { if (event.target === dialog) closeViewer(); });

export {};
