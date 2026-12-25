// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

// Applies the saved or system theme before the first paint, so that dark mode does not flash
// light. A file, because the Content-Security-Policy allows no inline script.
(function () {
  var saved = localStorage.getItem('stoa-theme');
  var systemIsDark = window.matchMedia('(prefers-color-scheme:dark)').matches;
  if (saved === 'dark' || (saved !== 'light' && systemIsDark)) {
    document.documentElement.classList.add('dark');
  }
})();
