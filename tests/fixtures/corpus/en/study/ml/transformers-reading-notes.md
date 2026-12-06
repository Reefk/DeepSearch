# Reading notes: transformer models

## Self-attention

Every word (or word piece) in the input is turned into three vectors: a query, a key and a value. The query of one position is compared with the keys of all positions. The comparison scores are normalized with a softmax, and the result is used to take a weighted average of the values. In this way each position collects information from the other positions that matter for it.

## Multi-head attention

Instead of one attention calculation, the model runs several in parallel, called heads, each with its own smaller queries, keys and values. Different heads can specialize: one might follow grammar, another might link a pronoun to its noun. The outputs are joined and mixed by a final linear layer.

## Positional encoding

Attention by itself does not know the order of the words, because it only compares vectors. A positional encoding is added to the input so the model can tell the first word from the last. The original paper used fixed sine and cosine waves, and many newer models learn the positions or rotate the vectors.

## Encoder-only and decoder-only

- **Encoder-only (BERT):** reads the whole text in both directions. Good for understanding tasks such as classification and search embeddings.
- **Decoder-only (GPT):** reads from left to right and predicts the next word. Good for generating text.
- A third family has both parts and is used for translation.

## The cost of attention

Every position is compared with every other position, so a sequence of length n needs n times n comparisons. The cost grows with the square of the sequence length: doubling the text makes attention four times as expensive. This is why long inputs are hard, and why many papers try to make attention cheaper.
