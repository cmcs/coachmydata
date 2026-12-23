"""
AWS Bedrock client for Claude AI interactions
"""
import boto3
import json
import os

from ai_setup import explained
from llm_client import ResponseTruncated


class BedrockClient:
    """Client for interacting with AWS Bedrock Claude models"""

    def __init__(self):
        """Initialize Bedrock client with extended timeout"""
        from botocore.config import Config

        # Increase timeout for long AI generation tasks (training plans can take 2-3 minutes)
        config = Config(
            read_timeout=180,  # 3 minutes
            connect_timeout=10,
            retries={'max_attempts': 2}
        )

        self.client = boto3.client(
            service_name='bedrock-runtime',
            region_name=os.getenv('AWS_REGION', 'eu-west-1'),
            config=config
        )
        self.model_id = os.getenv('BEDROCK_MODEL_ID', 'amazon.nova-pro-v1:0')
        self.model_lite = os.getenv('BEDROCK_MODEL_LITE', 'amazon.nova-micro-v1:0')

    def converse(self, messages, tools=None, max_iterations=10):
        """
        Converse with Claude using the Bedrock Converse API
        Handles tool calling loop automatically

        Args:
            messages: List of message dicts with 'role' and 'content'
            tools: List of tool definitions for Claude to use
            max_iterations: Maximum tool calling iterations

        Returns:
            Final response dict with 'role' and 'content'
        """
        conversation = messages.copy()

        for iteration in range(max_iterations):
            # Build converse request
            request = {
                'modelId': self.model_id,
                'messages': conversation
            }

            if tools:
                request['toolConfig'] = {
                    'tools': tools
                }

            # Call Bedrock
            response = self.client.converse(**request)

            # Get response message
            output_message = response['output']['message']
            conversation.append(output_message)

            # Check stop reason
            stop_reason = response['stopReason']

            if stop_reason == 'end_turn':
                # Normal completion - return final message
                return output_message

            elif stop_reason == 'tool_use':
                # Claude wants to use tools
                tool_results = []

                for content_block in output_message['content']:
                    if 'toolUse' in content_block:
                        tool_use = content_block['toolUse']
                        tool_use_id = tool_use['toolUseId']
                        tool_name = tool_use['name']
                        tool_input = tool_use['input']

                        # Execute tool (will be implemented by caller)
                        print(f"Claude wants to use tool: {tool_name} with input: {tool_input}")

                        # For now, return empty result - caller will override this
                        tool_results.append({
                            'toolUseId': tool_use_id,
                            'content': [{'text': 'Tool execution not implemented'}]
                        })

                # Add tool results to conversation
                conversation.append({
                    'role': 'user',
                    'content': [{'toolResult': result} for result in tool_results]
                })

                # Continue loop to get next response
                continue

            else:
                # Other stop reasons (max_tokens, etc)
                return output_message

        # Max iterations reached
        return {
            'role': 'assistant',
            'content': [{'text': 'I apologize, but I reached the maximum number of tool calls. Please try rephrasing your question.'}]
        }

    @explained
    def converse_with_tool_handler(self, messages, tools, tool_handler, system_prompt=None, max_iterations=10, max_tokens=4096, model_id=None):
        """
        Converse with automatic tool execution

        Args:
            messages: List of message dicts
            tools: List of tool definitions
            tool_handler: Function that takes (tool_name, tool_input) and returns result
            system_prompt: Optional system prompt/instructions
            max_iterations: Maximum tool calling iterations

        Returns:
            Final response message
        """
        conversation = messages.copy()

        for iteration in range(max_iterations):
            request = {
                'modelId': model_id or self.model_id,
                'messages': conversation
            }

            if system_prompt:
                request['system'] = [{'text': system_prompt}]

            if tools:
                request['toolConfig'] = {
                    'tools': tools
                }

            request['inferenceConfig'] = {'maxTokens': max_tokens}

            response = self.client.converse(**request)
            output_message = response['output']['message']
            conversation.append(output_message)

            stop_reason = response['stopReason']

            if stop_reason == 'end_turn':
                return output_message

            elif stop_reason == 'tool_use':
                tool_results = []

                for content_block in output_message['content']:
                    if 'toolUse' in content_block:
                        tool_use = content_block['toolUse']
                        tool_use_id = tool_use['toolUseId']
                        tool_name = tool_use['name']
                        tool_input = tool_use['input']

                        try:
                            # Execute tool using handler
                            result = tool_handler(tool_name, tool_input)

                            tool_results.append({
                                'toolUseId': tool_use_id,
                                'content': [{'json': result}]
                            })
                        except Exception as e:
                            tool_results.append({
                                'toolUseId': tool_use_id,
                                'content': [{'text': f'Error: {str(e)}'}]
                            })

                # Add tool results to conversation
                conversation.append({
                    'role': 'user',
                    'content': [{'toolResult': result} for result in tool_results]
                })

                continue

            elif stop_reason == 'max_tokens':
                # Returning the truncated message here surfaces downstream as a
                # JSON parse error, which hides the real cause. Say what happened.
                raise ResponseTruncated(
                    f"Model response hit the {max_tokens} output token limit and was "
                    f"truncated. Raise max_tokens or generate in smaller chunks."
                )

            else:
                return output_message

        return {
            'role': 'assistant',
            'content': [{'text': 'Maximum tool iterations reached.'}]
        }
