/**
 * @jest-environment jsdom
 */

import "@testing-library/jest-dom";
import React from "react";
import { fireEvent, render, screen } from "@testing-library/react";

import HamburgerMenu from "./HamburgerMenu";
import { NAV_SECTIONS, NAV_FOOTER_LINKS } from "../data/navConfig";

jest.mock("../features/auth", () => ({
  useAuth: () => ({ user: { id: 7, username: "player1" } }),
}));

const renderMenu = (props = {}) =>
  render(
    <HamburgerMenu
      open
      hideBuiltInButton
      onPageChange={jest.fn()}
      onClose={jest.fn()}
      {...props}
    />,
  );

// Every clickable entry in the drawer, top to bottom, as the config defines it.
const expectedButtons = () => [
  { label: "1(800)BIZARRE", page: "home" },
  { label: "×" },
  ...NAV_SECTIONS.flatMap((section) => [
    { label: `${section.num}${section.title}▶` },
    ...section.groups.flatMap((g) => g.links).filter((l) => !l.soon),
  ]),
  ...NAV_FOOTER_LINKS,
];

describe("HamburgerMenu renders from navConfig", () => {
  test("buttons appear in config order with config labels", () => {
    renderMenu();
    expect(screen.getAllByRole("button").map((b) => b.textContent)).toEqual(
      expectedButtons().map((b) => b.label),
    );
  });

  test("group headings render as subheaders", () => {
    renderMenu();
    NAV_SECTIONS.flatMap((s) => s.groups)
      .filter((g) => g.heading)
      .forEach((g) =>
        expect(screen.getByText(g.heading)).toHaveClass("nav-subheader"),
      );
  });

  test("soon links render as non-clickable spans", () => {
    renderMenu();
    const soon = NAV_SECTIONS.flatMap((s) => s.groups)
      .flatMap((g) => g.links)
      .filter((l) => l.soon);
    expect(soon.map((l) => l.label)).toEqual(["Virtual Table"]);
    soon.forEach((l) => {
      const el = screen.getByText(l.label);
      expect(el.tagName).toBe("SPAN");
      expect(el).toHaveClass("nav-item", "nav-item-soon");
    });
  });

  test("footer links are separated by dots", () => {
    renderMenu();
    expect(screen.getAllByText("·")).toHaveLength(NAV_FOOTER_LINKS.length - 1);
  });

  test("clicking a link navigates to its config page and payload", () => {
    const onPageChange = jest.fn();
    const onClose = jest.fn();
    renderMenu({ onPageChange, onClose });
    const buttons = screen.getAllByRole("button");
    expectedButtons().forEach((link, i) => {
      if (!link.page) return;
      onPageChange.mockClear();
      onClose.mockClear();
      fireEvent.click(buttons[i]);
      expect(onPageChange).toHaveBeenCalledWith(link.page, link.payload);
      expect(onClose).toHaveBeenCalledTimes(1);
    });
  });

  test("Report Error opens the mailto link", () => {
    const original = window.location;
    delete window.location;
    window.location = { href: "" };
    try {
      renderMenu();
      fireEvent.click(screen.getByRole("button", { name: "Report Error" }));
      expect(window.location.href).toBe(
        "mailto:?subject=1(800)BIZARRE%20error%20report",
      );
    } finally {
      window.location = original;
    }
  });
});
