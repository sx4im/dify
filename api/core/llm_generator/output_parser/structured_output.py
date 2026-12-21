import json
import re
from collections.abc import Generator, Mapping, Sequence
from copy import deepcopy
from enum import StrEnum
from typing import Any, Literal, NotRequired, cast, overload

import json_repair
from pydantic import TypeAdapter, ValidationError
from typing_extensions import TypedDict

from core.llm_generator.output_parser.errors import OutputParserError
from core.llm_generator.prompts import STRUCTURED_OUTPUT_PROMPT
from core.model_manager import ModelInstance
from graphon.model_runtime.callbacks.base_callback import Callback
from graphon.model_runtime.entities.llm_entities import (
    LLMResult,
    LLMResultChunk,
    LLMResultChunkDelta,
    LLMResultChunkWithStructuredOutput,
    LLMResultWithStructuredOutput,
)
from graphon.model_runtime.entities.message_entities import (
    AssistantPromptMessage,
    PromptMessage,
    PromptMessageTool,
    SystemPromptMessage,
    TextPromptMessageContent,
)
from graphon.model_runtime.entities.model_entities import AIModelEntity, ParameterRule


class ResponseFormat(StrEnum):
    """Constants for model response formats"""

    JSON_SCHEMA = "json_schema"  # model's structured output mode. some model like gemini, gpt-4o,  support this mode.
    JSON = "JSON"  # model's json mode. some model like claude support this mode.
    JSON_OBJECT = "json_object"  # json mode's another alias. some model like deepseek-chat, qwen use this alias.


class SpecialModelType(StrEnum):
    """Constants for identifying model types"""

    GEMINI = "gemini"
    OLLAMA = "ollama"


class ModelParameters(TypedDict, extra_items=Any):
    """Model parameters handed to an invocation of this parser.

    ``json_schema`` and ``response_format`` are the keys negotiated here for
    structured output. Every other provider parameter passes through untouched,
    so unknown keys have to stay legal.
    """

    json_schema: NotRequired[str]
    response_format: NotRequired[str]


_MODEL_PARAMETERS_ADAPTER: TypeAdapter[ModelParameters] = TypeAdapter(ModelParameters)


def parse_model_parameters(raw: Mapping[str, Any] | None = None) -> ModelParameters:
    """Parse raw model parameters into the typed shape at the boundary."""
    return _MODEL_PARAMETERS_ADAPTER.validate_python(dict(raw or {}))


@overload
def invoke_llm_with_structured_output(
    *,
    provider: str,
    model_schema: AIModelEntity,
    model_instance: ModelInstance,
    prompt_messages: Sequence[PromptMessage],
    json_schema: Mapping[str, Any],
    model_parameters: Mapping | None = None,
    tools: Sequence[PromptMessageTool] | None = None,
    stop: list[str] | None = None,
    stream: Literal[True],
    callbacks: list[Callback] | None = None,
    request_metadata: Mapping[str, object] | None = None,
) -> Generator[LLMResultChunkWithStructuredOutput]: ...
@overload
def invoke_llm_with_structured_output(
    *,
    provider: str,
    model_schema: AIModelEntity,
    model_instance: ModelInstance,
    prompt_messages: Sequence[PromptMessage],
    json_schema: Mapping[str, Any],
    model_parameters: Mapping | None = None,
    tools: Sequence[PromptMessageTool] | None = None,
    stop: list[str] | None = None,
    stream: Literal[False],
    callbacks: list[Callback] | None = None,
    request_metadata: Mapping[str, object] | None = None,
) -> LLMResultWithStructuredOutput: ...
@overload
def invoke_llm_with_structured_output(
    *,
    provider: str,
    model_schema: AIModelEntity,
    model_instance: ModelInstance,
    prompt_messages: Sequence[PromptMessage],
    json_schema: Mapping[str, Any],
    model_parameters: Mapping | None = None,
    tools: Sequence[PromptMessageTool] | None = None,
    stop: list[str] | None = None,
    stream: bool = True,
    callbacks: list[Callback] | None = None,
    request_metadata: Mapping[str, object] | None = None,
) -> LLMResultWithStructuredOutput | Generator[LLMResultChunkWithStructuredOutput]: ...
def invoke_llm_with_structured_output(
    *,
    provider: str,
    model_schema: AIModelEntity,
    model_instance: ModelInstance,
    prompt_messages: Sequence[PromptMessage],
    json_schema: Mapping[str, Any],
    model_parameters: Mapping | None = None,
    tools: Sequence[PromptMessageTool] | None = None,
    stop: list[str] | None = None,
    stream: bool = True,
    callbacks: list[Callback] | None = None,
    request_metadata: Mapping[str, object] | None = None,
) -> LLMResultWithStructuredOutput | Generator[LLMResultChunkWithStructuredOutput]:
    """
    Invoke large language model with structured output
    1. This method invokes model_instance.invoke_llm with json_schema
    2. Try to parse the result as structured output

    :param prompt_messages: prompt messages
    :param json_schema: json schema
    :param model_parameters: model parameters
    :param tools: tools for tool calling
    :param stop: stop words
    :param stream: is stream response
    :param callbacks: callbacks
    :return: full response or stream response chunk generator result
    """

    # handle native json schema
    model_parameters_with_json_schema = parse_model_parameters(model_parameters)

    if model_schema.support_structure_output:
        model_parameters_with_json_schema = _handle_native_json_schema(
            provider, model_schema, json_schema, model_parameters_with_json_schema, model_schema.parameter_rules
        )
    else:
        # Set appropriate response format based on model capabilities
        _set_response_format(model_parameters_with_json_schema, model_schema.parameter_rules)

        # handle prompt based schema
        prompt_messages = _handle_prompt_based_schema(
            prompt_messages=prompt_messages,
            structured_output_schema=json_schema,
        )

    llm_result = model_instance.invoke_llm(
        prompt_messages=list(prompt_messages),
        model_parameters=model_parameters_with_json_schema,
        tools=tools,
        stop=stop,
        stream=stream,
        callbacks=callbacks,
        request_metadata=request_metadata,
    )

    if isinstance(llm_result, LLMResult):
        if not isinstance(llm_result.message.content, str):
            raise OutputParserError(
                f"Failed to parse structured output, LLM result is not a string: {llm_result.message.content}"
            )

        return LLMResultWithStructuredOutput(
            structured_output=_parse_structured_output(llm_result.message.content),
            model=llm_result.model,
            message=llm_result.message,
            usage=llm_result.usage,
            system_fingerprint=llm_result.system_fingerprint,
            prompt_messages=llm_result.prompt_messages,
        )
    else:

        def generator() -> Generator[LLMResultChunkWithStructuredOutput]:
            result_text: str = ""
            prompt_messages: Sequence[PromptMessage] = []
            system_fingerprint: str | None = None
            for event in llm_result:
                if isinstance(event, LLMResultChunk):
                    prompt_messages = event.prompt_messages
                    system_fingerprint = event.system_fingerprint

                    match event.delta.message.content:
                        case str():
                            result_text += event.delta.message.content
                        case list():
                            for item in event.delta.message.content:
                                if isinstance(item, TextPromptMessageContent):
                                    result_text += item.data

                yield LLMResultChunkWithStructuredOutput(
                    model=model_schema.model,
                    prompt_messages=prompt_messages,
                    system_fingerprint=system_fingerprint,
                    delta=event.delta,
                )

            yield LLMResultChunkWithStructuredOutput(
                structured_output=_parse_structured_output(result_text),
                model=model_schema.model,
                prompt_messages=prompt_messages,
                system_fingerprint=system_fingerprint,
                delta=LLMResultChunkDelta(
                    index=0,
                    message=AssistantPromptMessage(content=""),
                    usage=None,
                    finish_reason=None,
                ),
            )

        return generator()


def _handle_native_json_schema(
    provider: str,
    model_schema: AIModelEntity,
    structured_output_schema: Mapping,
    model_parameters: ModelParameters,
    rules: list[ParameterRule],
) -> ModelParameters:
    """
    Handle structured output for models with native JSON schema support.

    :param model_parameters: Model parameters to update
    :param rules: Model parameter rules
    :return: Updated model parameters with JSON schema configuration
    """
    # Process schema according to model requirements
    schema_json = _prepare_schema_for_model(provider, model_schema, structured_output_schema)

    # Set JSON schema in parameters
    model_parameters["json_schema"] = json.dumps(schema_json, ensure_ascii=False)

    # Set appropriate response format if required by the model
    for rule in rules:
        if rule.name == "response_format" and ResponseFormat.JSON_SCHEMA in rule.options:
            model_parameters["response_format"] = ResponseFormat.JSON_SCHEMA

    return model_parameters


def _set_response_format(model_parameters: ModelParameters, rules: list[ParameterRule]) -> None:
    """
    Set the appropriate response format parameter based on model rules.

    :param model_parameters: Model parameters to update
    :param rules: Model parameter rules
    """
    for rule in rules:
        if rule.name == "response_format":
            if ResponseFormat.JSON in rule.options:
                model_parameters["response_format"] = ResponseFormat.JSON
            elif ResponseFormat.JSON_OBJECT in rule.options:
                model_parameters["response_format"] = ResponseFormat.JSON_OBJECT


def _handle_prompt_based_schema(
    prompt_messages: Sequence[PromptMessage], structured_output_schema: Mapping
) -> list[PromptMessage]:
    """
    Handle structured output for models without native JSON schema support.
    This function modifies the prompt messages to include schema-based output requirements.

    Args:
        prompt_messages: Original sequence of prompt messages

    Returns:
        list[PromptMessage]: Updated prompt messages with structured output requirements
    """
    # Convert schema to string format
    schema_str = json.dumps(structured_output_schema, ensure_ascii=False)

    # Find existing system prompt with schema placeholder
    system_prompt = next(
        (prompt for prompt in prompt_messages if isinstance(prompt, SystemPromptMessage)),
        None,
    )
    structured_output_prompt = STRUCTURED_OUTPUT_PROMPT.replace("{{schema}}", schema_str)
    # Prepare system prompt content
    system_prompt_content = (
        structured_output_prompt + "\n\n" + system_prompt.content
        if system_prompt and isinstance(system_prompt.content, str)
        else structured_output_prompt
    )
    system_prompt = SystemPromptMessage(content=system_prompt_content)

    # Extract content from the last user message

    filtered_prompts = [prompt for prompt in prompt_messages if not isinstance(prompt, SystemPromptMessage)]
    updated_prompt = [system_prompt] + filtered_prompts

    return updated_prompt


_LEADING_THINK_BLOCK = re.compile(r"\s*<think(?:\s[^>]*)?>.*?</think\s*>", re.IGNORECASE | re.DOTALL)
_IDENTIFIER_KEY = re.compile(r"[A-Za-z_$][\w$-]*|\d+")


def _strip_leading_think_blocks(result_text: str) -> str | None:
    """Return the answer after leading <think> blocks, or None if there is no usable answer.

    Reasoning models (and Bedrock with thinking_display=omitted, which emits an
    empty block) concatenate the block ahead of the answer. Dropping only the
    leading prefix keeps literal <think> tags inside the answer intact. An
    unclosed block, or nothing after the blocks, returns None so the caller
    keeps the previous repair behaviour for truncated responses.
    """
    answer_text = result_text
    stripped = False
    while match := _LEADING_THINK_BLOCK.match(answer_text):
        answer_text = answer_text[match.end() :]
        stripped = True
    if not stripped or not answer_text.strip():
        return None
    return answer_text.lstrip()


def _key_appears_in_source(key: str, source_text: str) -> bool:
    quoted_forms = {
        json.dumps(key),
        json.dumps(key, ensure_ascii=False),
        "'" + key.replace("\\", "\\\\").replace("'", "\\'") + "'",
    }
    if any(re.search(re.escape(form) + r"\s*:", source_text) for form in quoted_forms):
        return True
    # json_repair also accepts unquoted identifier keys, e.g. {key: "value"}.
    return bool(_IDENTIFIER_KEY.fullmatch(key) and re.search(r"(?<![\w$-])" + re.escape(key) + r"\s*:", source_text))


def _repair_invented_keys(repaired: Any, source_text: str) -> list[str]:
    """Keys in the repaired output that never appear as keys in the model text.

    A stray unescaped quote inside a string value makes json_repair split the
    string and turn the following words into new keys. Those keys then fail
    schema validation as "Additional properties", naming a key the model never
    wrote. Repair may fix syntax, but it must not invent structure.
    """
    invented: list[str] = []
    match repaired:
        case dict():
            for key, value in repaired.items():
                if isinstance(key, str) and not _key_appears_in_source(key, source_text):
                    invented.append(key)
                invented.extend(_repair_invented_keys(value, source_text))
        case list():
            for item in repaired:
                invented.extend(_repair_invented_keys(item, source_text))
    return invented


def _parse_structured_output(result_text: str) -> Mapping[str, Any]:
    # Strip a leading reasoning block before the strict parse, so a valid
    # answer after an empty <think> block does not depend on json_repair.
    answer_text = _strip_leading_think_blocks(result_text)
    candidates = [answer_text, result_text] if answer_text is not None else [result_text]
    for index, candidate_text in enumerate(candidates):
        try:
            parsed = TypeAdapter(Mapping).validate_json(candidate_text)
        except ValidationError as caught_error:
            # if the candidate is not valid json, try to repair it
            temp_parsed = json_repair.loads(candidate_text)
            match temp_parsed:
                case dict():
                    structured_output = cast(dict, temp_parsed)
                case list():
                    structured_output = next((item for item in temp_parsed if isinstance(item, dict)), {})
                case _:
                    if index + 1 < len(candidates):
                        # The answer after the reasoning block cannot be repaired;
                        # keep whatever the full text repaired to before.
                        continue
                    raise OutputParserError(f"Failed to parse structured output: {result_text}") from caught_error
            if _repair_invented_keys(structured_output, candidate_text):
                raise OutputParserError(
                    f"Failed to parse structured output, model output was not valid JSON: {result_text}"
                ) from caught_error
            return structured_output
        if not isinstance(parsed, dict):
            raise OutputParserError(f"Failed to parse structured output: {result_text}")
        return parsed
    raise OutputParserError(f"Failed to parse structured output: {result_text}")


def _prepare_schema_for_model(provider: str, model_schema: AIModelEntity, schema: Mapping):
    """
    Prepare JSON schema based on model requirements.

    Different models have different requirements for JSON schema formatting.
    This function handles these differences.

    :param schema: The original JSON schema
    :return: Processed schema compatible with the current model
    """

    # Deep copy to avoid modifying the original schema
    processed_schema = dict(deepcopy(schema))

    # Apply model-specific transformations
    if SpecialModelType.GEMINI in model_schema.model:
        remove_additional_properties(processed_schema)
        return processed_schema
    elif SpecialModelType.OLLAMA in provider:
        return processed_schema
    else:
        # Default format with name field
        return {"schema": processed_schema, "name": "llm_response"}


def remove_additional_properties(schema: dict[str, Any] | list[Any] | None) -> None:
    """
    Remove additionalProperties fields from JSON schema.
    Used for models like Gemini that don't support this property.

    :param schema: JSON schema to modify in-place; values that are not a
        mapping are left untouched
    """
    if not isinstance(schema, dict):
        return

    # Remove additionalProperties at current level
    schema.pop("additionalProperties", None)

    # Process nested structures recursively
    for value in schema.values():
        match value:
            case dict():
                remove_additional_properties(value)
            case list():
                for item in value:
                    if isinstance(item, dict):
                        remove_additional_properties(item)
