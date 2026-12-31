"""Convert ASCII punctuation in a subtitle. The host owns cue identity and timing."""
def cue(text,index):
    return text.translate(str.maketrans(',!?','，！？'))
