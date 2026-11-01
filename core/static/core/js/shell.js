(function () {
  if (window.mailForgeShell) return;
  window.mailForgeShell = true;

  var appSelector = '.app';
  var drawerSelector = '[data-sidebar-toggle]';
  var focusableSelector = 'a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])';
  var drawerOpen = false;
  var previousOverflow = '';
  var returnFocus = null;
  var modalInstances = new WeakMap();
  var openModals = [];
  var previousModalOverflow = '';
  var modalFocusReturn = new WeakMap();
  var themeAnimationTimeout = null;

  function getModalFocusable(modal) {
    return Array.prototype.slice.call(modal.querySelectorAll(focusableSelector))
      .filter(function (element) {
        return !element.hidden && element.getAttribute('aria-hidden') !== 'true';
      });
  }

  function MailForgeModal(element) {
    if (!element) throw new Error('A modal element is required.');
    var instance = modalInstances.get(element);
    if (instance) return instance;
    this.element = element;
    modalInstances.set(element, this);
  }

  MailForgeModal.getInstance = function (element) {
    return element ? modalInstances.get(element) || null : null;
  };

  MailForgeModal.prototype.show = function () {
    var modal = this.element;
    if (modal.classList.contains('is-open')) return;
    modalFocusReturn.set(modal, document.activeElement);
    if (!openModals.length) {
      previousModalOverflow = document.body.style.overflow;
      document.body.style.overflow = 'hidden';
    }
    openModals.push(modal);
    modal.classList.add('is-open');
    modal.setAttribute('aria-hidden', 'false');
    modal.setAttribute('aria-modal', 'true');
    modal.setAttribute('role', 'dialog');
    var focusable = getModalFocusable(modal);
    (focusable[0] || modal).focus();
  };

  MailForgeModal.prototype.hide = function (restoreFocus) {
    var modal = this.element;
    if (!modal.classList.contains('is-open')) return;
    modal.classList.remove('is-open');
    modal.setAttribute('aria-hidden', 'true');
    modal.removeAttribute('aria-modal');
    openModals = openModals.filter(function (openModal) {
      return openModal !== modal;
    });
    if (!openModals.length) document.body.style.overflow = previousModalOverflow;
    if (restoreFocus !== false) {
      var previousFocus = modalFocusReturn.get(modal);
      if (previousFocus && previousFocus.isConnected && typeof previousFocus.focus === 'function') {
        previousFocus.focus();
      }
    }
  };

  window.MailForgeModal = MailForgeModal;

  function getModalFromTrigger(trigger) {
    var selector = trigger.getAttribute('data-bs-target') || trigger.getAttribute('href');
    if (!selector || selector.charAt(0) !== '#') return null;
    return document.querySelector(selector);
  }

  function closeOpenModals(restoreFocus) {
    openModals.slice().forEach(function (modal) {
      var instance = MailForgeModal.getInstance(modal) || new MailForgeModal(modal);
      instance.hide(restoreFocus);
    });
  }

  function getApp() {
    return document.querySelector(appSelector);
  }

  function getSidebar(app) {
    return app ? app.querySelector('[data-sidebar]') : null;
  }

  function isMobile() {
    return window.matchMedia('(max-width: 1023px)').matches;
  }

  function syncThemeButton() {
    var button = document.querySelector('[data-theme-toggle]');
    if (!button) return;

    var dark = document.documentElement.dataset.theme === 'dark'
      || (!document.documentElement.dataset.theme && window.matchMedia('(prefers-color-scheme: dark)').matches);
    button.setAttribute('aria-label', dark ? 'Switch to light theme' : 'Switch to dark theme');
    button.setAttribute('aria-pressed', dark ? 'true' : 'false');
    var label = button.querySelector('[data-theme-label]');
    if (label) label.textContent = dark ? 'Dark theme' : 'Light theme';
  }

  function setDrawerOpen(open, restoreFocus) {
    var app = getApp();
    var sidebar = getSidebar(app);
    var toggle = app && app.querySelector(drawerSelector);
    if (!app || !sidebar || !toggle) return;

    drawerOpen = Boolean(open && isMobile());
    app.classList.toggle('drawer-open', drawerOpen);
    toggle.setAttribute('aria-expanded', drawerOpen ? 'true' : 'false');
    toggle.setAttribute('aria-label', drawerOpen ? 'Close navigation' : 'Open navigation');
    sidebar.setAttribute('aria-hidden', isMobile() && !drawerOpen ? 'true' : 'false');
    sidebar.inert = isMobile() && !drawerOpen;

    if (drawerOpen) {
      returnFocus = toggle;
      previousOverflow = document.body.style.overflow;
      document.body.style.overflow = 'hidden';
      var firstItem = sidebar.querySelector(focusableSelector);
      if (firstItem) firstItem.focus();
      return;
    }

    document.body.style.overflow = previousOverflow;
    if (restoreFocus && returnFocus && returnFocus.isConnected) returnFocus.focus();
    returnFocus = null;
  }

  function initializeShell() {
    var app = getApp();
    if (!app) return;
    syncThemeButton();
    if (!isMobile()) {
      setDrawerOpen(false, false);
      return;
    }

    var sidebar = getSidebar(app);
    if (sidebar && !drawerOpen) {
      sidebar.setAttribute('aria-hidden', 'true');
      sidebar.inert = true;
    }
  }

  function handleTurboLoad() {
    if (drawerOpen) setDrawerOpen(false, false);
    initializeShell();
  }

  document.addEventListener('click', function (event) {
    var target = event.target;
    if (!(target instanceof Element)) return;

    var modalTrigger = target.closest('[data-bs-toggle="modal"]');
    if (modalTrigger) {
      var targetModal = getModalFromTrigger(modalTrigger);
      if (targetModal) {
        event.preventDefault();
        (MailForgeModal.getInstance(targetModal) || new MailForgeModal(targetModal)).show();
      }
      return;
    }

    var modalDismiss = target.closest('[data-bs-dismiss="modal"]');
    if (modalDismiss) {
      var parentModal = modalDismiss.closest('.ui-modal');
      if (parentModal) {
        event.preventDefault();
        (MailForgeModal.getInstance(parentModal) || new MailForgeModal(parentModal)).hide();
      }
      return;
    }

    if (target.classList.contains('ui-modal')) {
      (MailForgeModal.getInstance(target) || new MailForgeModal(target)).hide();
      return;
    }

    if (target.closest(drawerSelector)) {
      event.preventDefault();
      setDrawerOpen(!drawerOpen, false);
      return;
    }

    if (target.closest('[data-sidebar-close]')) {
      setDrawerOpen(false, true);
      return;
    }

    if (target.closest('.app-sidebar .nav-link, .app-sidebar .brand-area')) {
      setDrawerOpen(false, false);
      return;
    }

    if (target.closest('[data-theme-toggle]')) {
      var dark = document.documentElement.dataset.theme === 'dark'
        || (!document.documentElement.dataset.theme && window.matchMedia('(prefers-color-scheme: dark)').matches);
      var theme = dark ? 'light' : 'dark';
      var root = document.documentElement;
      if (themeAnimationTimeout) window.clearTimeout(themeAnimationTimeout);
      root.classList.add('theme-anim');
      root.dataset.theme = theme;
      try {
        window.localStorage.setItem('mailforge-theme', theme);
      } catch (error) {
        // The current page theme still applies when storage is unavailable.
      }
      themeAnimationTimeout = window.setTimeout(function () {
        root.classList.remove('theme-anim');
        themeAnimationTimeout = null;
      }, 250);
      syncThemeButton();
      return;
    }

    if (target.closest('[data-flash-dismiss]')) {
      var banner = target.closest('.flash-banner');
      if (banner) banner.remove();
    }
  });

  document.addEventListener('keydown', function (event) {
    var activeModal = openModals[openModals.length - 1];
    if (activeModal) {
      if (event.key === 'Escape') {
        event.preventDefault();
        (MailForgeModal.getInstance(activeModal) || new MailForgeModal(activeModal)).hide();
        return;
      }

      if (event.key === 'Tab') {
        var modalFocusable = getModalFocusable(activeModal);
        if (!modalFocusable.length) {
          event.preventDefault();
          activeModal.focus();
          return;
        }
        var firstModalItem = modalFocusable[0];
        var lastModalItem = modalFocusable[modalFocusable.length - 1];
        if (event.shiftKey && (document.activeElement === firstModalItem || !activeModal.contains(document.activeElement))) {
          event.preventDefault();
          lastModalItem.focus();
        } else if (!event.shiftKey && (document.activeElement === lastModalItem || !activeModal.contains(document.activeElement))) {
          event.preventDefault();
          firstModalItem.focus();
        }
      }
      return;
    }

    if (!drawerOpen || !isMobile()) return;

    if (event.key === 'Escape') {
      setDrawerOpen(false, true);
      return;
    }

    if (event.key !== 'Tab') return;
    var sidebar = getSidebar(getApp());
    if (!sidebar) return;
    var focusable = Array.prototype.slice.call(sidebar.querySelectorAll(focusableSelector))
      .filter(function (element) {
        return !element.hasAttribute('inert') && element.getAttribute('aria-hidden') !== 'true';
      });
    if (!focusable.length) {
      event.preventDefault();
      sidebar.focus();
      return;
    }

    var first = focusable[0];
    var last = focusable[focusable.length - 1];
    if (event.shiftKey && (document.activeElement === first || !sidebar.contains(document.activeElement))) {
      event.preventDefault();
      last.focus();
    } else if (!event.shiftKey && (document.activeElement === last || !sidebar.contains(document.activeElement))) {
      event.preventDefault();
      first.focus();
    }
  });

  window.addEventListener('resize', function () {
    if (!isMobile() && drawerOpen) setDrawerOpen(false, false);
    initializeShell();
  });

  document.addEventListener('turbo:load', handleTurboLoad);
  document.addEventListener('turbo:before-cache', function () {
    closeOpenModals(false);
  });
  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', initializeShell, { once: true });
  } else {
    initializeShell();
  }
}());
