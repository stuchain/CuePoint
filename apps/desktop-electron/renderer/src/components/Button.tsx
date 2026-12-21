import type { ComponentPropsWithRef, ReactElement, ReactNode } from "react";
import { PixelIcon } from "./PixelIcon";
import { PixelSpinner } from "./PixelSpinner";
import { PIXEL_ICONS, type PixelIconName } from "./pixelIcons";
import "./Button.css";

/**
 * One standard look (`.cp-btn`) and six roles:
 * - `primary`: violet fill; at most one per area.
 * - `secondary` (also `standard`): neutral grey; the default when no variant is named (C5).
 * - `write`: green fill (`--accent-write`), for the buttons that write to the user's files (Sync to
 *   files, Export to Rekordbox, Write tags).
 * - `danger`: red outline, for a destructive action that opens a question or acts at once.
 * - `danger-confirm`: red fill; only the confirm button of a delete dialog.
 * - `quiet`: text only ("More about this", "See every change").
 */
export type ButtonVariant =
    | "primary"
    | "secondary"
    | "standard"
    | "write"
    | "danger"
    | "danger-confirm"
    | "quiet";

interface ButtonBaseProps extends Omit<ComponentPropsWithRef<"button">, "children"> {
    variant?: ButtonVariant;
    loading?: boolean;
    /**
     * Looks and acts disabled but stays a focus stop (aria-disabled, with a click guard). For the
     * button that was just pressed and is waiting on its own work: a real `disabled` makes Chromium
     * drop focus to the page (A6).
     */
    softDisabled?: boolean;
    /** `"sm"` is for rows and chips (T12): 80% of the control height. */
    size?: "sm";
    /**
     * A button that opens a menu or a list (area 63): its word, then a small chevron-down 8 away
     * ("Add filter ⌄"). The chevron is the small pixel icon (--icon-size-sm), the same everywhere,
     * and `aria-haspopup="menu"` is set unless the caller gives its own. A button that goes
     * somewhere is a LinkButton with its "›" instead.
     */
    menu?: boolean;
}

interface LabelledButtonProps extends ButtonBaseProps {
    iconOnly?: false;
    /** A pixel icon by name, or an element, before the words. */
    icon?: ReactElement | PixelIconName;
    /** A pixel icon by name, or an element, after the words. */
    iconEnd?: ReactElement | PixelIconName;
    children?: ReactNode;
}

/** A button that is only its icon (T10): it has no words, so it must be named. */
interface IconOnlyButtonProps extends ButtonBaseProps {
    iconOnly: true;
    icon: ReactElement | PixelIconName;
    iconEnd?: never;
    "aria-label": string;
    children?: never;
}

export type ButtonProps = LabelledButtonProps | IconOnlyButtonProps;

function drawIcon(icon: ReactElement | PixelIconName): ReactNode {
    if (
        typeof icon === "string" &&
        Object.prototype.hasOwnProperty.call(PIXEL_ICONS, icon)
    ) {
        // Always the small size: an icon in a button is as tall as its words, never 24 (area 62).
        return <PixelIcon name={icon as PixelIconName} size="sm" />;
    }
    return icon;
}

export function Button(props: ButtonProps) {
    const {
        variant = "secondary",
        loading = false,
        softDisabled = false,
        size,
        icon,
        iconEnd,
        menu = false,
        iconOnly = false,
        children,
        className = "",
        disabled,
        onClick,
        ...rest
    } = props;
    // A loading button is aria-disabled with a click guard, not `disabled`: Chromium takes focus
    // off a button that becomes disabled, which dropped a keyboard user (and a screen reader)
    // to the page while their action ran (A6).
    const isDisabled = disabled;
    const look = variant === "standard" ? "secondary" : variant;
    const classes = [
        "cp-btn",
        `cp-btn--${look}`,
        iconOnly ? "cp-btn--icon" : "",
        menu && !iconOnly ? "cp-btn--menu" : "",
        size === "sm" ? "cp-btn--sm" : "",
        loading ? "cp-btn--loading" : "",
        className,
    ]
        .filter(Boolean)
        .join(" ");
    return (
        <button
            type="button"
            className={classes}
            disabled={isDisabled}
            aria-disabled={(loading || softDisabled) && !disabled ? true : undefined}
            onClick={
                loading || softDisabled
                    ? (event) => {
                          event.preventDefault();
                      }
                    : onClick
            }
            aria-busy={loading ? true : undefined}
            aria-haspopup={menu ? "menu" : undefined}
            {...rest}
        >
            {/* Loading lays the spinner over the unchanged content (hidden, still in the layout), so
                the button keeps its size (M346). */}
            {loading && (
                <span className="cp-btn__spinner">
                    <PixelSpinner label={null} />
                </span>
            )}
            {icon && <span className="cp-btn__icon">{drawIcon(icon)}</span>}
            {!iconOnly && <span className="cp-btn__label">{children}</span>}
            {iconEnd && !iconOnly && <span className="cp-btn__icon cp-btn__icon--end">{drawIcon(iconEnd)}</span>}
            {menu && !iconOnly && (
                <span className="cp-btn__menu" aria-hidden="true">
                    <PixelIcon name="chevron-down" size="sm" />
                </span>
            )}
        </button>
    );
}
