import asyncio

# Shared lock to prevent background tasks from interrupting user input
input_lock = asyncio.Lock()
