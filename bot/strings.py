"""All user-facing English UI strings. Icons live in bot/ui.py, never here."""

APP_NAME = "ForgeMend"
TAGLINE = "Build Android APKs with AI"
PICK_ACTION = "Pick an action:"

# Screen titles
T_CODEGEN = "Code Generator"
T_KEYS = "Keys & GitHub"
T_APK = "APK Workflow"
T_STATUS = "Status"
T_HELP = "Help"
T_SETTINGS = "App Settings"

# Screen descriptions
D_CODEGEN = "Describe a page or paste an error.\nI generate the code or the fix."
D_KEYS = "Provider keys and GitHub access.\nManaged by the admin."
D_KEYS_DENIED = "This section is for the bot admin only."
D_APK = "Upload a ZIP with index.html,\nor paste your HTML to build an APK."
D_STATUS = "Live health check of providers and GitHub.\nAdmin only."
D_STATUS_DENIED = "Diagnostics are for the bot admin only."
D_HELP = (
    "/start or /menu - main menu\n"
    "/ai &lt;prompt&gt; - generate code\n"
    "/build - make an APK\n"
    "/settings - app options\n"
    "/myid - your Telegram id"
)

# Buttons
B_CODEGEN = "Code Generator"
B_KEYS = "Keys & GitHub"
B_APK = "APK Workflow"
B_STATUS = "Status"
B_HELP = "Help"
B_BACK = "Back"
B_NEW_REQUEST = "New request"
B_SETTINGS = "App Settings"
B_REFINE = "Refine"
B_REGEN = "Regenerate"
B_GET_FILE = "Get file"
B_BUILD_APK = "Build APK"

# Progress
S_VALIDATING = "Validating request…"
S_GENERATING = "Generating APK code…"
S_POLISHING = "Polishing & verifying output…"
S_DONE = "Done · Ready to use"
S_FAILED = "Failed"

# Workflow / providers
CACHE_HIT = "Reused cached result for this request."
BUSY = "Please wait — a build is already running for you."
FALLBACK_NOTICE = "Primary provider unavailable. Switching to fallback…"
ALL_FAILED = "All providers failed. Please try again later."
NO_PROVIDER = "No AI provider is configured. Ask the admin to set GEMINI_API_KEY or GROQ_API_KEY."
TRUNCATED = "The AI output was cut off. Please try again."
RETRY_PROMPT = "Return the COMPLETE output. Do not truncate."

ASK_PROMPT = "Describe the page or code you want,\nor paste an error to debug."
ASK_REFINE = "What should I change?"
NOTHING_YET = "Nothing here yet."
UNKNOWN_COMMAND = "Unknown command. Try /help."
GENERIC_ERROR = "Something went wrong. The admin has been notified."
