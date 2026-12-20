// Applies the saved or system color theme before first paint, so dark mode
// does not flash light. Loaded as a file because the Content-Security-Policy
// in nginx.conf.template does not allow inline scripts (CAB-3151).
(function () {
  var t = localStorage.getItem('stoa-theme');
  var d =
    t === 'dark' || (t !== 'light' && window.matchMedia('(prefers-color-scheme:dark)').matches);
  if (d) document.documentElement.classList.add('dark');
})();
