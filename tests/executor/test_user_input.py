from executor.user_input import UserInputSource, user_input_tools


def test_user_input_tools_list_and_read_session_sources() -> None:
    sources = [
        UserInputSource(
            reference="session://user-input/0",
            name="request.json",
            media_type="application/json",
            kind="memory",
            value=b'{"approved": true}',
        ),
        UserInputSource(
            reference="session://user-input/1",
            name="paystub.png",
            media_type="image/png",
            kind="memory",
            value=b"image-bytes",
        ),
    ]
    list_inputs, read_input = user_input_tools(sources)

    listed = list_inputs.invoke({})
    text = read_input.invoke(
        {"reference": "session://user-input/0", "offset": 0, "limit": 8}
    )
    image = read_input.invoke({"reference": "session://user-input/1"})

    assert "request.json" in listed
    assert text == '{"approv'
    assert image[0]["type"] == "image"
    assert image[0]["source"]["media_type"] == "image/png"
