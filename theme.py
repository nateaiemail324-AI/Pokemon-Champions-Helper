"""Colors shared by every tab."""
BG = "#1e1f24"
PANEL = "#2a2c33"
TEXT = "#f2f2f2"
MUTED = "#9aa0aa"
SLOT_DEFAULT = "#34363e"
STATUS_COLORS = {
    "bring": "#2e9e4f",    # green
    "neutral": "#e08a1e",  # orange
    "leave": "#c93838",    # red
}
CELL_GOOD, CELL_EVEN, CELL_BAD = "#2b6e40", "#7a5a22", "#7d2f2f"  # table backgrounds
BTN = dict(relief="flat", font=("Segoe UI", 10, "bold"), padx=12, pady=5, cursor="hand2",
           bg="#3d4250", fg=TEXT, activebackground="#4c5262", activeforeground=TEXT)
SMALL_BTN = dict(BTN, font=("Segoe UI", 9, "bold"), padx=8, pady=3, bg="#4a4f5e", activebackground="#5a6072")
MEGA_ON = "#8a4fd0"   # Mega button when the Mega form is in use
FIELD_ON = "#2f6fd6"  # Field button when the Pokemon is on the field
