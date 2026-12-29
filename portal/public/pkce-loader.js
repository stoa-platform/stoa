// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

// Loads the PKCE polyfill, on non-secure local dev origins only (see pkce-polyfill.js).
// A file, because the Content-Security-Policy allows no inline script.
(function () {
  var host = location.hostname;
  var isLocal = host === 'localhost' || host.endsWith('.localhost') || host.endsWith('.local');
  if (window.isSecureContext || !isLocal) return;

  var script = document.createElement('script');
  script.src = '/pkce-polyfill.js';
  document.head.appendChild(script);
})();
