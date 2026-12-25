import { createRouter, createWebHistory } from 'vue-router';
import { visitPart } from './stores/stockSync';

const router = createRouter({
  history: createWebHistory(),
  // Search restores scroll after its refreshed cards have rendered.
  scrollBehavior: (to, _from, saved) => to.name === 'search' ? false : saved || { top: 0 },
  routes: [
    { path: '/', name: 'home', component: () => import('./views/HomeView.vue') },
    { path: '/search', name: 'search', component: () => import('./views/SearchView.vue') },
    { path: '/parts/:id(\\d+)', name: 'part', component: () => import('./views/PartDetailView.vue'), props: true },
    { path: '/parts/:id(\\d+)/stock/:recordId(\\d+)/action', name: 'stock-action', component: () => import('./views/StockActionView.vue') },
    { path: '/history', name: 'history', component: () => import('./views/HistoryView.vue') },
    { path: '/compare', name: 'compare', component: () => import('./views/CompareView.vue') },
    { path: '/:pathMatch(.*)*', redirect: '/' },
  ],
});

let searchReturnTo = '/search';
router.beforeEach((to, from) => {
  if (from.name === 'search') searchReturnTo = from.fullPath;
  // The existing detail back-link intentionally stays /search; recover the
  // last search URL here, without coupling the parallel detail implementation.
  if (from.name === 'part' && to.name === 'search' && !Object.keys(to.query).length
      && searchReturnTo !== '/search') return searchReturnTo;
});

router.afterEach((to, _from, failure) => {
  if (!failure && to.name === 'part') visitPart(Number(to.params.id));
});

export default router;
