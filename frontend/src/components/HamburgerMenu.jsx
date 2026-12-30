import React, { useState, useEffect, useCallback } from "react";
import { createPortal } from "react-dom";
import { Menu, X } from "lucide-react";
import { useAuth } from "../features/auth";
import { NAV_SECTIONS, NAV_FOOTER_LINKS } from "../data/navConfig";
import "./HamburgerMenu.css";

export default function HamburgerMenu({
  open,
  onToggle,
  onClose,
  currentPage,
  onPageChange,
  characters = [],
  onSelectCharacter,
  onNewCharacter,
  hideBuiltInButton = false,
  isAuthenticated = false,
  onLogin,
  onLogout,
}) {
  const { user } = useAuth();
  const [expanded, setExpanded] = useState({
    play: true,
    rules: false,
    library: false,
  });

  const handleNav = useCallback(
    (page, payload) => {
      onPageChange?.(page, payload);
      onClose?.();
    },
    [onPageChange, onClose],
  );

  const followLink = useCallback(
    (link) => {
      if (link.href) {
        window.location.href = link.href;
        onClose?.();
      } else {
        handleNav(link.page, link.payload);
      }
    },
    [handleNav, onClose],
  );

  useEffect(() => {
    const handler = (e) => {
      if (e.key === "Escape" && open) onClose?.();
    };
    window.addEventListener("keydown", handler);
    return () => window.removeEventListener("keydown", handler);
  }, [open, onClose]);

  const toggleSection = (key) => {
    setExpanded((prev) => ({ ...prev, [key]: !prev[key] }));
  };

  const drawer = (
    <div className="hm-poc">
      <div
        role="presentation"
        className={`nav-overlay${open ? " open" : ""}`}
        onClick={onClose}
        onKeyDown={(e) => e.key === "Escape" && onClose?.()}
      />
      <nav
        className={`nav-drawer${open ? " open" : ""}`}
        aria-label="Main navigation"
      >
        <div className="nav-drawer-top">
          <button
            type="button"
            className="nav-logo"
            onClick={() => handleNav("home")}
          >
            1(800)BIZARRE
          </button>
          <button
            type="button"
            className="nav-close"
            aria-label="Close menu"
            onClick={onClose}
          >
            ×
          </button>
        </div>

        {NAV_SECTIONS.map((section) => (
          <div className="nav-section" key={section.key}>
            <button
              type="button"
              className={`nav-section-header${expanded[section.key] ? " expanded" : ""}`}
              onClick={() => toggleSection(section.key)}
              aria-expanded={expanded[section.key]}
            >
              <span className="nav-section-num">{section.num}</span>
              <span className="nav-section-title">{section.title}</span>
              <span className="nav-section-chevron">▶</span>
            </button>
            <div
              className={`nav-section-items${expanded[section.key] ? " expanded" : ""}`}
              id={`nav-${section.key}`}
            >
              {section.groups.map((group, groupIndex) => (
                <React.Fragment key={group.heading || groupIndex}>
                  {group.heading && (
                    <div
                      className="nav-subheader"
                      style={groupIndex > 0 ? { marginTop: 8 } : undefined}
                    >
                      {group.heading}
                    </div>
                  )}
                  {group.links.map((link) =>
                    link.soon ? (
                      <span key={link.label} className="nav-item nav-item-soon">
                        {link.label}
                      </span>
                    ) : (
                      <button
                        key={link.label}
                        type="button"
                        className="nav-item"
                        onClick={() => followLink(link)}
                      >
                        {link.label}
                      </button>
                    ),
                  )}
                </React.Fragment>
              ))}
            </div>
          </div>
        ))}

        <div className="nav-footer">
          {isAuthenticated && user?.username && (
            <div className="nav-footer-user">
              <span className="nav-footer-user-name">
                {(user.username || "").toUpperCase()}
              </span>
              {typeof onLogout === "function" && (
                <button
                  type="button"
                  className="nav-footer-signout"
                  onClick={() => {
                    onLogout();
                    onClose?.();
                  }}
                >
                  Sign Out
                </button>
              )}
            </div>
          )}
          <div className="nav-footer-links">
            {NAV_FOOTER_LINKS.map((link, index) => (
              <React.Fragment key={link.label}>
                {index > 0 && (
                  <span
                    className="nav-footer-link"
                    style={{ cursor: "default", opacity: 0.4 }}
                  >
                    ·
                  </span>
                )}
                <button
                  type="button"
                  className="nav-footer-link"
                  onClick={() => followLink(link)}
                >
                  {link.label}
                </button>
              </React.Fragment>
            ))}
          </div>
        </div>
      </nav>
    </div>
  );

  return (
    <>
      {!hideBuiltInButton && (
        <button
          type="button"
          className="hm-builtin-hamburger"
          onClick={onToggle}
          aria-label="Toggle menu"
        >
          {open ? <X size={20} /> : <Menu size={20} />}
        </button>
      )}
      {typeof document !== "undefined" && createPortal(drawer, document.body)}
    </>
  );
}
