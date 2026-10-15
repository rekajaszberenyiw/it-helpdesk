"""Welcome / login screen for unauthenticated users."""

import streamlit as st

from src.ui.client import api


def render_welcome() -> None:
    """Render the welcome screen shown before login."""
    spacer_left, login, spacer_right = st.columns([1, 1.1, 1])

    with login:
        st.markdown('<div class="login-brand">IT / SUPPORT</div>', unsafe_allow_html=True)
        st.markdown('<div class="login-kicker">Secure access</div>', unsafe_allow_html=True)
        st.markdown('<h1 class="login-title">IT Helpdesk</h1>', unsafe_allow_html=True)
        st.markdown('<p class="login-copy">Sign in to continue</p>', unsafe_allow_html=True)

        with st.form("login_form"):
            st.markdown("### Sign in")
            username = st.text_input("Username", key="login_user")
            password = st.text_input("Password", type="password", key="login_pass")
            submitted = st.form_submit_button("Sign in", type="primary", use_container_width=True)

        st.markdown(
            '<div class="demo-credentials"><strong>Demo access</strong><br>'
            "Admin: <code>admin</code> / <code>admin123</code><br>"
            "Employee: <code>employee</code> / <code>emp123</code></div>",
            unsafe_allow_html=True,
        )
        st.markdown(
            '<div class="login-status">● API available</div>'
            if api.health_check()
            else '<div class="login-status">● API unavailable</div>',
            unsafe_allow_html=True,
        )

        if submitted:
            user_info = api.login(username, password)
            if user_info:
                st.session_state.logged_in = True
                st.session_state.username = user_info["username"]
                st.session_state.user_role = user_info["role"]
                st.session_state.user_name = user_info["full_name"]
                st.rerun()
            elif api.health_check():
                st.error("The username or password is incorrect.")
            else:
                st.error("The service is unavailable. Try again when the API is online.")
