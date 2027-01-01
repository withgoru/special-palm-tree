import { execFileSync } from 'node:child_process';

/** "#99" for a squash merge, else the short commit, else empty: shown in the menu. */
export function buildLabel(log: () => string = headCommit) {
	try {
		const [short, subject = ''] = log().trim().split('\n');
		const pull = /\(#(\d+)\)$/.exec(subject);
		return pull ? `#${pull[1]}` : short;
	} catch {
		return '';
	}
}

/** The server builds from a checkout of the commit it deploys (deploy/lib/deploy.py). */
function headCommit() {
	return execFileSync('git', ['log', '-1', '--format=%h%n%s'], {
		encoding: 'utf8',
		stdio: ['ignore', 'pipe', 'ignore']
	});
}
