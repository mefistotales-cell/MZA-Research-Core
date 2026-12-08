# MZA evidence synthesis pilot
The initial reasoning module reuses the existing model_router; no second router.
Returns bounded evidence, source URLs and explicit limitations. A valid citation ID is not proof that the model's claim is correct; independent factual verification is still required. No publishing or tool execution.
Pilot permits only Groq and Mistral, and disables the router's long retry sleep. Actual billing settings and quotas must be checked before activation. Model usage DB must not point at the shared research snapshot or active archive. No provider calls are made by the unit tests. Do not connect the module to live API until quota isolation, latency, authentication and factual verification are tested.
