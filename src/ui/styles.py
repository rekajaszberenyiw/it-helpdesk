"""Shared visual styles for the Streamlit application."""

import streamlit as st


def apply_app_styles(show_sidebar: bool = True) -> None:
    """Apply the shared light, compact IT operations theme."""
    st.markdown(
        """
        <style>
        :root {
            --canvas: #f4f7f5;
            --surface: #ffffff;
            --ink: #183330;
            --muted: #667874;
            --line: #dce5e1;
            --teal: #14766e;
            --teal-dark: #0d5c56;
            --coral: #c7664c;
        }

        html, body, [class*="css"] {
            font-family: "Aptos", "Segoe UI", sans-serif;
            color: var(--ink);
            letter-spacing: 0;
        }

        .stApp {
            background-color: var(--canvas);
        }

        [data-testid="stHeader"] {
            background: transparent;
        }

        .stDeployButton,
        #MainMenu,
        footer {
            display: none !important;
        }

        [data-testid="stSidebar"] {
            background: #edf2ef;
            border-right: 1px solid var(--line);
        }

        [data-testid="stSidebar"] > div:first-child {
            padding-top: 1.2rem;
        }

        .block-container {
            max-width: 1120px;
            padding-top: 2rem;
            padding-bottom: 5rem;
        }

        h1, h2, h3 {
            color: var(--ink);
            letter-spacing: 0;
            font-weight: 650;
        }

        h1 {
            font-size: 2rem;
            line-height: 1.15;
        }

        [data-testid="stCaptionContainer"] {
            color: var(--muted);
        }

        .sidebar-brand {
            display: flex;
            align-items: center;
            gap: 0.65rem;
            margin: 0.3rem 0 2rem;
            color: var(--ink);
            font-size: 0.88rem;
            font-weight: 700;
        }

        .brand-mark {
            display: grid;
            place-items: center;
            width: 2.15rem;
            height: 2.15rem;
            border-radius: 7px;
            background: var(--teal);
            color: white;
            font-size: 0.8rem;
            letter-spacing: 0;
        }

        .login-brand {
            margin: 0 0 1.2rem;
            color: var(--teal);
            font-size: 0.85rem;
            font-weight: 750;
            text-align: center;
        }

        .login-kicker {
            margin: 0 0 0.55rem;
            color: var(--teal-dark);
            font-size: 0.72rem;
            font-weight: 700;
            text-transform: uppercase;
            text-align: center;
        }

        .login-status {
            margin-top: 1.1rem;
            color: var(--muted);
            font-size: 0.82rem;
            text-align: center;
        }

        .demo-credentials {
            margin-top: 1rem;
            color: var(--muted);
            font-size: 0.8rem;
            line-height: 1.8;
            text-align: center;
        }

        .login-title {
            margin: 0;
            color: var(--ink);
            font-size: 2rem;
            font-weight: 700;
            line-height: 1.2;
            text-align: center;
        }

        .login-title h3 {
            margin: 0 0 0.8rem;
        }

        [data-testid="stForm"] {
            padding: 1.5rem;
            border: 1px solid var(--line);
            border-radius: 8px;
            background: var(--surface);
            box-shadow: 0 12px 32px rgba(24, 51, 48, 0.06);
        }

        [data-testid="stTextInput"] input,
        [data-testid="stTextArea"] textarea {
            border-color: #cbd8d3;
            border-radius: 6px;
            background: #fff;
        }

        [data-testid="stTextInput"] input:focus,
        [data-testid="stTextArea"] textarea:focus {
            border-color: var(--teal);
            box-shadow: 0 0 0 1px var(--teal);
        }

        .stButton > button,
        [data-testid="stFormSubmitButton"] > button {
            min-height: 2.65rem;
            border-radius: 6px;
            font-weight: 650;
            transition: background-color 120ms ease, border-color 120ms ease;
        }

        [data-testid="stFormSubmitButton"] > button[kind="primary"],
        .stButton > button[kind="primary"] {
            border-color: var(--teal);
            background: var(--teal);
            color: white;
        }

        [data-testid="stFormSubmitButton"] > button[kind="primary"]:hover,
        .stButton > button[kind="primary"]:hover {
            border-color: var(--teal-dark);
            background: var(--teal-dark);
        }

        div[data-testid="stChatMessage"] {
            border: 1px solid var(--line);
            border-radius: 8px;
            background: var(--surface);
        }

        [data-testid="stMetric"] {
            border-left: 3px solid var(--coral);
            padding: 0.25rem 0 0.25rem 0.8rem;
        }

        [data-testid="stExpander"] {
            border-color: var(--line);
            border-radius: 6px;
        }

        @media (max-width: 700px) {
            .block-container {
                padding: 1.25rem 1rem 4rem;
            }

            h1 {
                font-size: 1.7rem;
            }

            [data-testid="stForm"] {
                padding: 1rem;
            }
        }
        </style>
        """,
        unsafe_allow_html=True,
    )

    if not show_sidebar:
        st.markdown(
            """
            <style>
            [data-testid="stSidebar"],
            [data-testid="stSidebarCollapsedControl"] {
                display: none !important;
            }
            </style>
            """,
            unsafe_allow_html=True,
        )
