import os
os.environ.setdefault("LANGCHAIN_TRACING_V2", "false")

from dotenv import load_dotenv
from core.logging_config import configure_logging
from core.orchestrator_agent import OrchestratorAgent, new_session


def main():
    load_dotenv()
    configure_logging()
    print("Hello! I'm your AI travel assistant.")
    print("Tell me where you'd like to go and I'll help plan your trip.\n")

    agent = OrchestratorAgent()
    session = new_session()

    while True:
        user_input = input("You: ")
        if user_input.lower() in ["exit", "quit", "bye"]:
            print("AI Travel Planner: Goodbye!")
            break

        try:
            session = agent.chat(user_input, session)
            last_ai = OrchestratorAgent.last_response(session)
            if last_ai:
                print(f"\nAI Travel Planner: {last_ai}\n")
        except Exception as exc:
            print(f"\nAI Travel Planner: I ran into an error: {str(exc).split(chr(10))[0]}")
            print("Please verify your API keys or retry in a moment.\n")


if __name__ == "__main__":
    main()
