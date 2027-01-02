import hashlib
import json

import torch

SAVE_EVERY = 250


def fingerprint(**facts):
    return hashlib.sha256(json.dumps(facts, sort_keys=True).encode("utf8")).hexdigest()


def place(root, fold):
    return root / "progress" / f"fold{fold}.pt"


def check_free(root, folds):
    for fold in folds:
        if place(root, fold).exists():
            raise SystemExit(f"{root} has an unfinished training of fold {fold}. Add --resume to go on, or choose a new --tag.")
        if (root / f"fold{fold}").exists() or (root / f"oof{fold}.npz").exists():
            raise SystemExit(f"{root} already has a trained fold {fold}. Choose a new --tag, so it is not overwritten.")


def is_finished(root, fold, report):
    return str(fold) in report["folds"] and (root / f"fold{fold}").exists() and not place(root, fold).exists()


class Progress:
    def __init__(self, path, model, optimizer, scheduler, randomGenerator, identity):
        self.path, self.identity = path, identity
        self.learned = {name: parameter for name, parameter in model.named_parameters() if parameter.requires_grad}
        self.optimizer, self.scheduler, self.randomGenerator = optimizer, scheduler, randomGenerator

    def save(self, **counts):
        state = dict(
            identity=self.identity,
            learned={name: parameter.detach().cpu() for name, parameter in self.learned.items()},
            optimizer=self.optimizer.state_dict(),
            scheduler=self.scheduler.state_dict(),
            choices=self.randomGenerator.getstate(),
            chance=torch.get_rng_state(),
            cardChance=torch.cuda.get_rng_state(),
            counts=counts,
        )
        self.path.parent.mkdir(parents=True, exist_ok=True)
        waiting = self.path.with_suffix(".part")
        torch.save(state, waiting)
        waiting.replace(self.path)

    def load(self):
        state = torch.load(self.path, map_location="cpu", weights_only=True)
        if state["identity"] != self.identity or state["learned"].keys() != self.learned.keys():
            raise SystemExit(f"{self.path} was saved with other rows or settings, so it cannot be resumed.")
        with torch.no_grad():
            for name, parameter in self.learned.items():
                parameter.copy_(state["learned"][name])
        self.optimizer.load_state_dict(state["optimizer"])
        self.scheduler.load_state_dict(state["scheduler"])
        self.randomGenerator.setstate(state["choices"])
        torch.set_rng_state(state["chance"])
        torch.cuda.set_rng_state(state["cardChance"])
        return state["counts"]
