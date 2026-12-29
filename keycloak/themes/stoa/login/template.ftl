<#--
  STOA layout for every page of the login theme. It keeps the sections and scripts of the
  Keycloak base layout (theme/base/login/template.ftl), which the base pages rely on.
  displayTagline is for the login page only.
-->
<#macro registrationLayout bodyClass="" displayInfo=false displayMessage=true displayRequiredFields=false displayTagline=false>
<!DOCTYPE html>
<html lang="${lang}"<#if realm.internationalizationEnabled> dir="${(locale.rtl)?then('rtl','ltr')}"</#if><#if !darkMode> class="stoa-light-only"</#if>>
<head>
    <meta charset="utf-8">
    <meta name="robots" content="noindex, nofollow">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <meta name="color-scheme" content="light${darkMode?then(' dark', '')}">

    <title>${msg("loginTitle")}</title>

    <link rel="icon" type="image/png" sizes="32x32" href="${url.resourcesPath}/img/favicon.png">
    <link rel="icon" type="image/svg+xml" href="${url.resourcesPath}/img/favicon.svg">
    <#list properties.styles?split(' ') as style>
    <link rel="stylesheet" href="${url.resourcesPath}/${style}">
    </#list>

    <script type="importmap">
        {
            "imports": {
                "rfc4648": "${url.resourcesCommonPath}/vendor/rfc4648/rfc4648.js"
            }
        }
    </script>
    <#if scripts??>
        <#list scripts as script>
    <script src="${script}"></script>
        </#list>
    </#if>
    <script type="module">
        <#outputformat "JavaScript">
        import { checkAuthSession, startSessionPolling } from ${(url.resourcesPath + "/js/authChecker.js")?c};

        startSessionPolling(${url.ssoLoginInOtherTabsUrl?c});
        <#if authenticationSession??>
        checkAuthSession(${authenticationSession.authSessionIdHash?c});
        </#if>
        </#outputformat>
    </script>
    <script type="module">
        // A second click on an identity provider link would break the sign-in that the first one started.
        document.addEventListener("click", (event) => {
            const link = event.target.closest("a[data-once-link]");
            if (link?.ariaDisabled === "true") {
                event.preventDefault();
            } else if (link) {
                link.ariaDisabled = "true";
            }
        });
    </script>
</head>

<body data-page-id="login-${pageId}">
    <main class="stoa-card">
        <header class="stoa-header">
            <#if displayTagline>
            <p class="stoa-badge">Open Source &bull; Apache 2.0</p>
            </#if>
            <div class="stoa-logo">
                <#-- Same drawing as shared/components/StoaLogo/StoaLogo.tsx -->
                <svg viewBox="0 0 32 32" width="48" height="48" aria-hidden="true">
                    <defs>
                        <linearGradient id="stoa-logo-gradient" x1="0%" y1="0%" x2="100%" y2="100%">
                            <stop offset="0%" stop-color="#047857"/>
                            <stop offset="100%" stop-color="#059669"/>
                        </linearGradient>
                    </defs>
                    <circle cx="16" cy="16" r="15" fill="url(#stoa-logo-gradient)"/>
                    <path d="M10 11 Q10 8,16 8 Q22 8,22 11 Q22 14,16 14 Q10 14,10 17 Q10 20,16 20 Q22 20,22 24 Q22 27,16 27" stroke="white" stroke-width="2.5" stroke-linecap="round" fill="none"/>
                    <circle cx="8" cy="14" r="1.5" fill="white" opacity="0.8"/>
                    <circle cx="24" cy="14" r="1.5" fill="white" opacity="0.8"/>
                    <circle cx="8" cy="20" r="1.5" fill="white" opacity="0.8"/>
                    <circle cx="24" cy="20" r="1.5" fill="white" opacity="0.8"/>
                </svg>
                <span>STOA</span>
            </div>
            <#if displayTagline>
            <p class="stoa-tagline">${msg("loginTitleHtml")}</p>
            </#if>
        </header>

        <h1 id="kc-page-title"><#nested "header"></h1>

        <#if auth?has_content && auth.showUsername() && !auth.showResetCredentials()>
            <#nested "show-username">
        <div id="kc-username">
            <span id="kc-attempted-username">${auth.attemptedUsername}</span>
            <a id="reset-login" href="${url.loginRestartFlowUrl}">${msg("restartLoginTooltip")}</a>
        </div>
        </#if>

        <#if displayRequiredFields>
        <p class="stoa-help"><span class="required">*</span> ${msg("requiredFields")}</p>
        </#if>

        <#-- An action that the user started does not need the warning that asks for it. -->
        <#if displayMessage && message?has_content && (message.type != 'warning' || !isAppInitiatedAction??)>
        <div class="alert alert-${message.type}">
            <span class="kc-feedback-text">${kcSanitize(message.summary)?no_esc}</span>
        </div>
        </#if>

        <#nested "form">

        <#if auth?has_content && auth.showTryAnotherWayLink()>
        <form id="kc-select-try-another-way-form" action="${url.loginAction}" method="post">
            <input type="hidden" name="tryAnotherWay" value="on">
            <button id="try-another-way" class="stoa-link" type="submit">${msg("doTryAnotherWay")}</button>
        </form>
        </#if>

        <#if switchOrganizationEnabled?? && switchOrganizationEnabled>
        <form id="kc-switch-organization-form" action="${url.loginAction}" method="post">
            <input type="hidden" name="switchOrganization" value="true">
            <button id="switch-organization" class="stoa-link" type="submit">${msg("doSwitchOrganization")}</button>
        </form>
        </#if>

        <#nested "socialProviders">

        <#if displayInfo>
        <div id="kc-info">
            <#nested "info">
        </div>
        </#if>
    </main>

    <footer class="stoa-footer">
        <#if realm.internationalizationEnabled && locale.supported?size gt 1>
        <nav id="kc-locale" class="stoa-links" aria-label="${msg("languages")}">
            <#list locale.supported as l>
            <a href="${l.url}" lang="${l.languageTag}"<#if l.languageTag == locale.currentLanguageTag> aria-current="true"</#if>>${l.label}</a>
            </#list>
        </nav>
        </#if>
        <p>&copy; 2026 <a href="https://gostoa.dev" target="_blank" rel="noopener">STOA Platform</a>. All rights reserved.</p>
        <p class="stoa-links">
            <a href="https://docs.gostoa.dev" target="_blank" rel="noopener">Docs</a>
            <a href="https://github.com/stoa-platform" target="_blank" rel="noopener">GitHub</a>
            <a href="https://discord.gostoa.dev" target="_blank" rel="noopener">Discord</a>
        </p>
    </footer>
</body>
</html>
</#macro>
