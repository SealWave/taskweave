def test_tool_result_keeps_brokered_image_out_of_plaintext_transcript():
    from app.agents.base_agent import _tool_result_message

    content = _tool_result_message("desktop_control", {
        "status": "executed", "screenshot": {"bytes": 3},
        "_agent_image_data_url": "data:image/png;base64,UE5H",
    })

    assert isinstance(content, list)
    assert content[0]["type"] == "text"
    assert "_agent_image_data_url" not in content[0]["text"]
    assert content[1] == {"type": "image_url", "image_url": {"url": "data:image/png;base64,UE5H"}}


def test_tool_result_rejects_a_non_png_visual_observation():
    from app.agents.base_agent import _tool_result_message

    content = _tool_result_message("desktop_control", {"_agent_image_data_url": "https://example.invalid/x"})

    assert isinstance(content, str)
    assert "invalid visual observation" in content
