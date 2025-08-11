import json
import re
import mysql.connector
from pymongo.collection import Collection
from pymongo.results import InsertOneResult, InsertManyResult, DeleteResult, UpdateResult
from pymongo import MongoClient
from vertexai.preview.generative_models import GenerativeModel

MODEL_NAME = "gemini-2.0-flash-lite-001"
model = GenerativeModel(MODEL_NAME)


def call_gemini(prompt: str) -> str:
    """
    Call the Gemini model and extract Python or SQL code from JSON response.
    """
    MAX_ATTEMPTS = 3
    for attempt in range(1, MAX_ATTEMPTS + 1):
        try:
            response = model.generate_content(prompt)
            if not (response and response.candidates and response.candidates[0].content.parts):
                print(f"Warning: empty response on attempt {attempt}")
                continue
            raw_text = response.candidates[0].content.parts[0].text.strip()
            cleaned_text = re.sub(r'^[^{]*({.*})[^}]*$', r'\1', raw_text, flags=re.DOTALL)
            result = json.loads(cleaned_text)
            if "code" in result:
                return result["code"]
            else:
                print(f"Warning: 'code' field not found in response on attempt {attempt}")
        except (json.JSONDecodeError, IndexError, KeyError, AttributeError) as e:
            print(f"Error parsing model output: {e}")
    return "### Mongocode Start\nresult = 'Failed to get valid code'\n### Mongocode End"


def execute_mongo_code(exec_code: str, mongo_client: MongoClient):
    """Execute generated MongoDB Python code."""
    start_marker = "### Mongocode Start"
    end_marker = "### Mongocode End"
    if start_marker in exec_code and end_marker in exec_code:
        code_to_run = exec_code.split(start_marker)[1].split(end_marker)[0].strip()
        local_vars = {"client": mongo_client}
        try:
            exec(code_to_run, {}, local_vars)
            return local_vars.get("result", "No result returned.")
        except Exception as e:
            return f"Execution error: {e}"
    else:
        return "No executable code block found."


def execute_mysql_code(exec_code: str, mysql_conn):
    """
    Allow Gemini to return plain SQL queries in triple quotes for execution.
    This keeps DB ops simple and safe for text-based instructions.
    """
    try:
        cursor = mysql_conn.cursor()
        for statement in exec_code.strip().split(";"):
            stmt = statement.strip()
            if stmt:
                cursor.execute(stmt)
        if cursor.with_rows:
            return cursor.fetchall()
        else:
            mysql_conn.commit()
            return "OK"
    except Exception as e:
        return f"Execution error: {e}"


def main():
    print("Welcome to Dynamic DB Chat with Gemini LLM!")
    db_type = input("Which database do you want to use? (mongo/mysql): ").strip().lower()

    if db_type == "mongo":
        mongo_uri = input("Enter your MongoDB URI (e.g., mongodb://user:pass@host:27017/): ").strip()
        try:
            mongo_client = MongoClient(mongo_uri)
            mongo_client.admin.command('ping')
            print("Connected to MongoDB.")
        except Exception as e:
            print(f"Error connecting to MongoDB: {e}")
            return

        print("You can now enter Mongo commands — e.g.")
        print("- create a database\n- create a collection\n- insert data into a collection\n- count documents")
        while True:
            user_input = input("You: ").strip()
            if user_input.lower() in ["exit", "quit", "q"]:
                break
            prompt = f"""
            You are an AI assistant that converts natural language MongoDB instructions into executable Python code using 'pymongo'.
            You have a MongoClient object named 'client'.

            Wrap your Python code ONLY between:
            ### Mongocode Start
            <python code here>
            ### Mongocode End

            Assign the operation result to 'result'.
            Return ONLY a JSON object with a single field "code" whose value is full Python code (with markers).

            User instruction: {user_input}
            """
            generated_code = call_gemini(prompt)
            execution_result = execute_mongo_code(generated_code, mongo_client)

            if isinstance(execution_result, str) and execution_result.startswith("Execution error:"):
                print(f"{execution_result}")
            elif isinstance(execution_result, int):
                print(f"There {'is' if execution_result == 1 else 'are'} {execution_result} document{'s' if execution_result != 1 else ''}.")
            elif isinstance(execution_result, InsertOneResult):
                print(f"Data inserted successfully with id {execution_result.inserted_id}.")
            elif isinstance(execution_result, InsertManyResult):
                print(f"{len(execution_result.inserted_ids)} documents inserted successfully.")
            elif isinstance(execution_result, DeleteResult):
                print(f"{execution_result.deleted_count} documents deleted.")
            elif isinstance(execution_result, UpdateResult):
                print(f"{execution_result.modified_count} document(s) updated.")
            elif isinstance(execution_result, Collection):
                print(f"Collection '{execution_result.name}' created successfully.")
            else:
                print(f"{execution_result}")

    elif db_type == "mysql":
        host = input("MySQL host (e.g., localhost): ").strip()
        user = input("MySQL username: ").strip()
        password = input("MySQL password: ").strip()
        database = input("Database name: ").strip()
        try:
            mysql_conn = mysql.connector.connect(host=host, user=user, password=password, database=database)
            print("Connected to MySQL.")
        except Exception as e:
            print(f"Error connecting to MySQL: {e}")
            return

        print("You can now enter MySQL commands — e.g.")
        print("- create a table\n- insert a record\n- select data\n- drop a table")
        while True:
            user_input = input("You: ").strip()
            if user_input.lower() in ["exit", "quit", "q"]:
                break
            prompt = f"""
            You are an AI assistant that converts natural language MySQL instructions into valid SQL queries.

            Wrap the SQL inside only triple quotes.
            Return ONLY a JSON object with a single field "code" whose value is the SQL query string.

            User instruction: {user_input}
            """
            generated_sql = call_gemini(prompt)
            execution_result = execute_mysql_code(generated_sql, mysql_conn)
            if isinstance(execution_result, str) and execution_result.startswith("Execution error:"):
                print(f"{execution_result}")
            elif execution_result == "OK":
                print("Query executed successfully.")
            else:
                print("Query result:", execution_result)

    else:
        print("Invalid choice. Please choose mongo or mysql.")


if __name__ == "__main__":
    main()
