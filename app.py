    summary = team_summary()
    sold = len(df[df["Status"] == "Sold"])
    unsold = len(df[df["Status"] == "Unsold"])
    pending = len(state.queue)
    st.progress((sold + unsold) / len(df),
                text=f"{sold} sold   ·   {unsold} unsold   ·   {pending} pending   ·   ₹{state.purse:,} L per team")
    # Draw charts only when requested so bidding stays quick.
    pages = ["Live auction", "Analysis", "Player register"]
    if not pending:
        pages = ["Analysis", "Player register"]
        # Offer the final file before rendering the charts. Every row is settled.
        st.download_button("Download Final Auction Data (CSV)", df.to_csv(index=False),
                           file_name="auction_results.csv", mime="text/csv",
                           type="primary", icon=":material/download:", on_click="ignore")
        st.success(f"Auction complete. {sold} sold and {unsold} unsold.")
    page = st.segmented_control("View", pages, default=pages[0], required=True,
                                label_visibility="collapsed")
    if page == "Live auction":
        live_auction(summary)
    elif page == "Player register":
        show_register(df)
    else:
        analysis(df, summary, sold, unsold)

    # A mid-auction file has a different name and can contain pending players.
    st.divider()
    if pending:
        st.download_button("Download progress (CSV)", df.to_csv(index=False),
                           file_name="auction_progress.csv", mime="text/csv",
                           icon=":material/download:", on_click="ignore")
    st.caption("Download before refreshing or resetting. Progress stays in this session only. L means lakh.")
    with st.expander("Auction controls"):
        if pending:
            st.button("Finish and mark all pending players unsold",
                      disabled=bool(state.leader), on_click=finish_early)
        confirm = st.checkbox("Discard this auction and return to setup")
        st.button("New auction", disabled=not confirm, on_click=reset_auction)


# Streamlit runs this section again whenever a button changes the auction.
with st.container(horizontal_alignment="center"):
    with st.container(width=1100):
        st.title("🏏 Local Premier League")
        st.markdown("Created by **Rajvir Kotwal (RajvirThePro)** and **Dhairyash Sharma (illuminati)**")
        st.caption("JAMMU & KASHMIR   ·   2026–27     |     CBSE Class 12 Informatics Practices (065)")
        if "players" not in state:
            setup()
        else:
            auction()
